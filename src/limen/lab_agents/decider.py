"""Il decisore AI del laboratorio: il job ``limen-lab-decider`` di ``lab-agents``.

La SPA non ha utenti (epica #69), quindi le decisioni che aspettavano una
persona le prende l'AI, e le ricorda (migrazione 131). Per ogni soggetto in
attesa, in quest'ordine:

1. **il gate deterministico**, quello che già esiste: il ricontrollo di
   :func:`limen.cli.lab_proposte.recheck` e il tetto giornaliero condiviso con
   il planner, la revisione di :mod:`limen.core.lab_review` con la decisione GO
   (solo per le misure che dichiarano un gate),
   :func:`limen.cli.lab_params.evaluate` (``parameter_promotion.decide``).
   Un gate fallito è un rifiuto (``reject``/``no_go``) senza chiamare il modello;
2. **il modello**, solo se il gate passa o non c'è, con le decisioni passate
   e il loro esito nel prompt (:func:`limen.core.lab_decider.select_memory`),
   e gli obiettivi delle epiche con la distanza che manca e, per un
   esperimento, l'effetto della sua corsa (:func:`limen.core.lab_objectives.decider_context`):
   contesto, mai un gate.
   Una scelta positiva poco sicura è ``hold``: niente cambia, e il soggetto
   non si richiede prima di ``hold_cooldown_hours``;
3. **l'esecuzione** con le funzioni dell'operatore (``lab proposals accept``,
   ``lab decide`` che non sovrascrive mai una persona, ``lab params approve``),
   attore ``ai-decider:<modello>``. La riga in ``lab_ai_decisions`` si scrive
   prima dell'azione e si chiude dopo, così un'azione senza riga non esiste.

Prima di ogni soggetto il decisore riguarda la pausa del laboratorio e rilegge
il soggetto: se nel frattempo una persona o il runner l'ha deciso, non scrive
niente. Un soggetto che fallisce non ferma il giro. Il modello non tocca mai
punteggi né allerte; il V1 resta il ripiego. Con il tetto mensile raggiunto
(``BudgetExceededError``, di cui ``BudgetSuperatoError`` è la forma di Limen)
il giro si ferma. Le versioni di parametri si attivano solo con ``LAB__APPLY``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from limen_agents.llm.budget import BudgetExceededError

from limen.core import lab_decider as ld
from limen.core import lab_objectives as lo
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.lab_agents.dependencies import LabAgentsDependencies

log = get_logger(__name__)

#: Il ruolo LLM del decisore (``LLM__MODELS__DECIDER``) e l'origine in ``spesa_llm``.
ROLE = "Decider"

#: I passi di un giro: prima i parametri (il soggetto più delicato), poi gli
#: esperimenti, poi le proposte, che dalle chiamate rimaste prendono il resto.
STEPS = ("parameter_versions", "experiments", "proposals")


def upper_label(decision: str) -> str:
    """``go`` → ``GO``, ``no_go`` → ``NO-GO``, ``inconclusive`` → ``INCONCLUSIVE``."""
    return decision.upper().replace("_", "-")


class _StopRoundError(Exception):
    """Il giro si ferma: tetto mensile raggiunto o laboratorio in pausa."""


@dataclass(slots=True)
class Report:
    decided: list[dict[str, Any]] = field(default_factory=list)
    llm_calls: int = 0
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    outcomes: dict[str, int] = field(default_factory=dict)
    budget_reached: bool = False
    paused: bool = False

    def as_metrics(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "decided": len(self.decided),
            "gate_decisions": sum(1 for d in self.decided if d["model"] is None),
            "llm_calls": self.llm_calls,
            "skipped": self.skipped,
            "failed": self.failed,
            "outcomes": self.outcomes,
            "budget_reached": self.budget_reached,
            "paused": self.paused,
        }


def _region(comando: str, parametri: dict[str, Any]) -> str | None:
    from limen.core.lab import COMANDI

    regola = COMANDI.get(comando)
    if regola is None or regola.aoi is None:
        return None
    value = str(parametri.get(regola.aoi, "")).strip()
    return value or None


def _scalars(metrics: dict[str, Any] | None, limit: int) -> dict[str, Any]:
    """Le foglie numeriche e testuali delle metriche, al più ``limit``."""
    from limen.core.lab_review import walk

    out: dict[str, Any] = {}
    for path, _key, value in walk(metrics or {}):
        if isinstance(value, bool | int | float | str) or value is None:
            out[path] = value
            if len(out) >= limit:
                break
    return out


@dataclass(frozen=True, slots=True)
class _Asked:
    verdict: ld.Verdict
    model: str
    spend_id: int | None


class Decider:
    """Un giro del decisore: soggetti in attesa, gate, modello, esecuzione, registro."""

    def __init__(self, deps: LabAgentsDependencies, cfg: ld.DeciderConfig) -> None:
        self.deps = deps
        self.cfg = cfg
        self.report = Report()
        self._client: Any = None
        self._client_failed = False
        self._memory: list[ld.PastDecision] = []
        self._held: set[tuple[str, int]] = set()
        self._progress: list[lo.ObjectiveProgress] = []
        self._runs: list[lo.Run] = []

    async def _load_objectives(self) -> None:
        """L'avanzamento degli obiettivi per il giro; senza, il contesto resta vuoto."""
        try:
            self._progress, self._runs = await lo.load_progress(datetime.now(UTC).date())
        except Exception as exc:  # il contesto è un aiuto: la sua assenza non ferma il giro
            log.warning("lab.decider.objectives_unavailable", error=f"{type(exc).__name__}: {exc}")
            self._progress, self._runs = [], []

    def _objectives(self, hazard: str | None, run: lo.Run | None = None) -> list[dict[str, Any]]:
        return lo.decider_context(self._progress, hazard, run, self._runs, datetime.now(UTC).date())

    async def _check_pause(self) -> None:
        from limen.core import lab_control

        if await lab_control.is_paused():
            self.report.paused = True
            raise _StopRoundError("laboratorio in pausa")

    async def _decide(
        self,
        subject: ld.Subject,
        decision: str,
        rationale: str,
        *,
        gate_passed: bool | None,
        action: Callable[[], Awaitable[bool]] | None = None,
        asked: _Asked | None = None,
    ) -> bool:
        """La riga, poi l'azione, poi la riga chiusa. Vero se la decisione è avvenuta.

        Senza ``action`` (``hold``) la riga nasce eseguita. Un'azione che non
        avviene (soggetto deciso nel frattempo) lascia una riga non eseguita, che
        nessuna lettura mostra."""
        from limen.data.repos import lab_ai_decisions_repo as repo

        model = None if asked is None else asked.model
        rid = await repo.record(
            repo.NewDecision(
                subject_kind=subject.kind,
                subject_id=subject.id,
                subject_label=subject.label,
                decision=decision,
                rationale_it=rationale,
                actor=ld.actor(model),
                hazard=subject.hazard,
                region=subject.region,
                evidence=dict(subject.facts),
                gate_passed=gate_passed,
                confidence=None if asked is None else asked.verdict.confidence,
                model=model,
                llm_spend_id=None if asked is None else asked.spend_id,
                executed=None if action is not None else True,
            )
        )
        if rid is None:
            return False
        done = True
        if action is not None:
            try:
                done = await action()
            except Exception:
                await repo.set_executed(rid, False)
                raise
            await repo.set_executed(rid, done)
        if done:
            self.report.decided.append(
                {"kind": subject.kind, "id": subject.id, "decision": decision, "model": model}
            )
        log.info(
            "lab.decider.decision",
            kind=subject.kind,
            subject=subject.id,
            decision=decision,
            gate_passed=gate_passed,
            model=model,
            executed=done,
        )
        return done

    async def _ask(self, subject: ld.Subject) -> _Asked | None:
        """La scelta del modello; ``None`` se non c'è (attesa, tetto di chiamate, guasto)."""
        if (subject.kind, subject.id) in self._held:
            return None
        if self.report.llm_calls >= self.cfg.max_llm_calls_per_run or self._client_failed:
            self.report.skipped.append(f"{subject.kind}:{subject.id}")
            return None
        from limen_agents.llm.base import ChatMessage

        from limen.data.repos import lab_ai_decisions_repo as repo

        if self._client is None:
            try:
                self._client = self.deps.llm_factory.create(ROLE)
            except Exception as exc:
                self._client_failed = True
                log.warning("lab.decider.no_client", error=f"{type(exc).__name__}: {exc}")
                return None
        system, user = ld.build_messages(
            subject, ld.select_memory(self._memory, subject, self.cfg), self.cfg
        )
        since = datetime.now(UTC)
        self.report.llm_calls += 1
        try:
            text = await self._client.chat(
                [
                    ChatMessage(role="system", content=system),
                    ChatMessage(role="user", content=user),
                ],
                temperature=0.0,
                max_tokens=self.cfg.llm.max_tokens,
            )
        except BudgetExceededError as exc:
            self.report.budget_reached = True
            raise _StopRoundError(str(exc)) from exc
        except Exception as exc:  # fornitore, rete: nessuna decisione, si riprova al giro dopo
            log.warning(
                "lab.decider.call_error",
                kind=subject.kind,
                subject=subject.id,
                error=f"{type(exc).__name__}: {exc}",
            )
            return None
        try:
            verdict = ld.parse_verdict(str(text), subject.kind, self.cfg)
        except ld.InvalidVerdictError as exc:
            log.warning("lab.decider.invalid_verdict", subject=subject.id, error=str(exc))
            return None
        try:
            spend = await repo.latest_spend(ROLE, since)
        except Exception:
            spend = None
        # Il modello che ha risposto davvero (dietro un nome del gateway può
        # esserci un ripiego): quello della riga di spesa, se c'è.
        if spend is not None:
            return _Asked(verdict, spend[1], spend[0])
        model = str(
            getattr(self._client, "effective_model", None)
            or getattr(self._client, "model", "")
            or ROLE
        )
        return _Asked(verdict, model, None)

    async def _each(
        self, kind: str, items: list[Any], one: Callable[[Any], Awaitable[None]]
    ) -> None:
        """Ogni soggetto, con la pausa riguardata prima; un errore non ferma il giro."""
        for item in items:
            await self._check_pause()
            try:
                await one(item)
            except _StopRoundError:
                raise
            except Exception:
                ident = getattr(item, "id", item)
                log.exception("lab.decider.subject_failed", kind=kind, subject=ident)
                self.report.failed.append(f"{kind}:{ident}")

    # --- proposte del planner -------------------------------------------------

    async def proposals(self) -> None:
        from limen.data.repos import lab_proposte_repo as repo

        pending = [x for x in await repo.lista(1000) if x.stato == "proposta"]
        await self._each("planner_proposal", pending, self._proposal)

    async def _proposal(self, p: Any) -> None:
        from limen.cli import lab_proposte
        from limen.core import lab_broker
        from limen.core.lab_planner import BASELINE
        from limen.data.repos import lab_proposte_repo as repo

        current = next((x for x in await repo.lista(1000) if x.id == p.id), None)
        if current is None or current.stato != "proposta":
            return
        today = datetime.now(UTC).date()
        subject = ld.Subject(
            kind="planner_proposal",
            id=p.id,
            label=p.nome,
            hazard=p.hazard,
            region=_region(p.comando, p.parametri),
            # Chi l'ha proposta (modello o baseline) no: il confronto #870 resta cieco.
            facts={
                "command": p.comando,
                "parameters": p.parametri,
                "hypothesis": p.ipotesi,
                "evidence_refs": list(p.prove),
                "created_at": p.creata_at.isoformat(),
            },
            objectives=self._objectives(p.hazard),
        )
        reasons = await lab_proposte.recheck(p, today)
        if reasons:
            why = "; ".join(reasons)
            await self._decide(
                subject,
                "reject",
                f"Il ricontrollo la ferma: {why}.",
                gate_passed=False,
                action=lambda: repo.rifiuta(p.id, da=ld.GATE_ACTOR, motivo=why),
            )
            return
        # Un tetto solo con la messa in coda automatica del planner.
        _, accepted = await repo.oggi(baseline=p.modello == BASELINE)
        if accepted >= lab_broker.policy().max_enqueued_per_day:
            self.report.skipped.append(f"planner_proposal:{p.id} (tetto giornaliero)")
            return
        asked = await self._ask(subject)
        if asked is None:
            return
        v = asked.verdict
        who = ld.actor(asked.model)

        async def _accept() -> bool:
            eid, message = await lab_proposte.accept(p.id, da=who, today=today)
            if eid is None:
                log.info("lab.decider.accept_refused", proposal=p.id, message=message)
            return eid is not None

        if v.decision == "accept":
            await self._decide(
                subject, "accept", v.rationale_it, gate_passed=None, action=_accept, asked=asked
            )
        elif v.decision == "reject":
            await self._decide(
                subject,
                "reject",
                v.rationale_it,
                gate_passed=None,
                action=lambda: repo.rifiuta(p.id, da=who, motivo=v.rationale_it),
                asked=asked,
            )
        else:
            await self._decide(subject, "hold", v.rationale_it, gate_passed=None, asked=asked)

    # --- esperimenti finiti ---------------------------------------------------

    async def experiments(self) -> None:
        from limen.data.repos import lab_ai_decisions_repo as repo

        ids = await repo.pending_experiments(self.cfg.experiments.max_age_days)
        await self._each("experiment", ids, self._experiment)

    async def _experiment(self, eid: int) -> None:
        from limen.cli import lab_azioni
        from limen.core import lab_review
        from limen.data.repos import esperimenti_repo

        # Riletto adesso: una persona può aver deciso dopo l'elenco.
        e = await esperimenti_repo.dettaglio(eid)
        if e is None or e.decisione is not None or not lab_review.declares_gate(e.metriche):
            return
        material = await esperimenti_repo.review_material(eid)
        if material is None:
            return
        try:
            doc = lab_review.review(material, decision="GO", now=datetime.now(UTC))
        except lab_review.NotReviewableError:
            return
        items = [
            {k: i[k] for k in ("id", "status", "blocking", "note", "evidence")}
            for i in doc["items"]
        ]
        subject = ld.Subject(
            kind="experiment",
            id=e.id,
            label=e.nome,
            hazard=e.hazard_type,
            region=_region(e.comando, e.parametri),
            facts={
                "command": e.comando,
                "description": e.descrizione,
                "parameters": e.parametri,
                "metrics": _scalars(e.metriche, self.cfg.experiments.max_metric_values),
                "review": items,
            },
            objectives=self._objectives(
                e.hazard_type,
                lo.Run(
                    e.id,
                    e.hazard_type,
                    e.comando,
                    e.parametri,
                    e.argomenti,
                    e.metriche,
                    e.finito_at,
                ),
            ),
        )

        def _write(
            label: str, note: str, who: str, *, force: bool
        ) -> Callable[[], Awaitable[bool]]:
            async def run() -> bool:
                esito = await lab_azioni.decidi(
                    e.id, label, note, force=force, actor=who, only_if_undecided=True
                )
                return esito.ok

            return run

        failing = set(doc["blocking_failures"])
        if failing:
            notes = "; ".join(f"{i['id']}: {i['note']}" for i in items if i["id"] in failing)
            # NO-GO solo se un gate dichiarato dice no: è una violazione
            # dimostrata. Un gate indeterminato o una voce d'infrastruttura
            # (provenienza, tasso di base) dicono che l'evidenza non basta:
            # INCONCLUSIVE, senza modello, che non può farne un GO (#978).
            if "no_go" in lab_review.gate_readings(e.metriche):
                decision, label = "no_go", "NO-GO"
                why = f"Un gate dichiarato non è superato ({notes})."
            else:
                decision, label = "inconclusive", "INCONCLUSIVE"
                why = f"Evidenza insufficiente per un GO o un NO-GO ({notes})."
            # Né NO-GO né INCONCLUSIVE cambiano qualcosa in servizio: si
            # registrano anche con voci bloccanti fallite.
            await self._decide(
                subject,
                decision,
                why,
                gate_passed=False,
                action=_write(label, why, ld.GATE_ACTOR, force=True),
            )
            return
        asked = await self._ask(subject)
        if asked is None:
            return
        v = asked.verdict
        label = upper_label(v.decision)
        await self._decide(
            subject,
            v.decision,
            v.rationale_it,
            gate_passed=True,
            action=_write(label, v.rationale_it, ld.actor(asked.model), force=False),
            asked=asked,
        )

    # --- versioni di parametri ------------------------------------------------

    async def parameter_versions(self) -> None:
        from limen.cli import lab_params
        from limen.data.repos import lab_parameters_repo as params_repo

        if not self.deps.settings.lab.apply:
            self.report.skipped.append("parameter_version (LAB__APPLY=false)")
            return
        versions = [
            v for h in HazardType for v in await params_repo.proposed(h.value, lab_params.KIND)
        ]
        await self._each("parameter_version", versions, self._version)

    async def _version(self, v: Any) -> None:
        from limen.cli import lab_azioni, lab_params
        from limen.core import parameter_promotion as pp
        from limen.data.repos import lab_parameters_repo as params_repo

        evidence = await lab_params.latest_evidence(v)
        decision, current = await lab_params.evaluate(v, apply_switch=True, evidence=evidence)
        if decision.action == "hold":
            return
        subject = ld.Subject(
            kind="parameter_version",
            id=v.id,
            label=lab_params.version_label(v),
            hazard=v.hazard,
            facts={
                "params": v.params,
                "benchmark_gate": v.gate,
                "active_params": None if current is None else current.params,
                "policy_checks": dict(decision.checks),
                "prospective": None
                if evidence is None
                else {
                    "events": evidence.events,
                    "episodes": evidence.episodes,
                    "lead_recall": evidence.lead_recall,
                    "reference_lead_recall": evidence.reference_lead_recall,
                    "load": evidence.load,
                    "reference_load": evidence.reference_load,
                },
            },
            objectives=self._objectives(v.hazard),
        )

        async def _still_proposed() -> bool:
            # Il runner può averla decisa dopo l'elenco: niente da scrivere.
            now = await params_repo.by_id(v.id)
            return now is not None and now.status == "proposed"

        def _reject(d: pp.Decision, who: str) -> Callable[[], Awaitable[bool]]:
            async def run() -> bool:
                await params_repo.record(v, d, actor=who)
                return True

            return run

        if decision.action == "reject":
            if not await _still_proposed():
                return
            why = "La policy la rifiuta: " + "; ".join(decision.reasons) + "."
            await self._decide(
                subject,
                "reject",
                why,
                gate_passed=False,
                action=_reject(decision, ld.GATE_ACTOR),
            )
            return
        asked = await self._ask(subject)
        if asked is None:
            return
        verdict = asked.verdict
        who = ld.actor(asked.model)
        if verdict.decision == "hold":
            await self._decide(subject, "hold", verdict.rationale_it, gate_passed=True, asked=asked)
            return
        if not await _still_proposed():
            return
        if verdict.decision == "activate":
            closed_by_db: list[str] = []

            async def _activate() -> bool:
                esito = await lab_azioni.params_approve(v.id, verdict.rationale_it, who)
                if not esito.ok:
                    log.warning(
                        "lab.decider.activation_refused",
                        version=v.id,
                        message=esito.message,
                        error=esito.error,
                    )
                if esito.code == lab_params.DB_REJECTED:
                    closed_by_db.append(esito.error)
                return esito.ok

            await self._decide(
                subject,
                "activate",
                verdict.rationale_it,
                gate_passed=True,
                action=_activate,
                asked=asked,
            )
            if closed_by_db:
                # Il database (135) ha chiuso la proposta per questa stessa
                # richiesta: lo stato di adesso è un rifiuto del gate, come per il
                # runner. Niente azione da ripetere, e nessuna persona da
                # sovrascrivere: la versione era `proposed` fino a questa chiamata.
                await self._decide(
                    replace(
                        subject,
                        facts={
                            **subject.facts,
                            "db_rejection": closed_by_db[0],
                            "requested": "activate",
                            "requested_rationale": verdict.rationale_it,
                        },
                    ),
                    "reject",
                    f"Rifiutata dal database dopo la richiesta d'attivazione: {closed_by_db[0]}.",
                    gate_passed=False,
                )
        else:
            await self._decide(
                subject,
                "reject",
                verdict.rationale_it,
                gate_passed=True,
                action=_reject(
                    pp.Decision(
                        "reject", (verdict.rationale_it,), dry_run=False, checks=decision.checks
                    ),
                    who,
                ),
                asked=asked,
            )

    # --- esiti ----------------------------------------------------------------

    async def outcomes(self) -> None:
        from limen.data.repos import lab_ai_decisions_repo as repo

        now = datetime.now(UTC)
        for pending in await repo.pending_outcomes():
            found = ld.outcome_of(pending.item, now=now, cfg=self.cfg)
            if found is None:
                continue
            if await repo.set_outcome(pending.id, found.outcome, found.note, found.self_assessed):
                self.report.outcomes[found.outcome] = self.report.outcomes.get(found.outcome, 0) + 1

    async def run_steps(self, steps: tuple[str, ...] = STEPS) -> Report:
        """Gli esiti, poi i soggetti dei passi dati, in quell'ordine."""
        from limen.data.repos import lab_ai_decisions_repo as repo

        await repo.reconcile_interrupted()
        # Prima gli esiti: la memoria del giro li vede già.
        await self.outcomes()
        self._memory = await repo.memory_pool(self.cfg.memory.pool)
        self._held = await repo.held_since(self.cfg.hold_cooldown_hours)
        await self._load_objectives()
        try:
            for step in steps:
                await getattr(self, step)()
        except _StopRoundError as exc:
            log.warning("lab.decider.round_stopped", reason=str(exc))
        return self.report


async def run_lab_decider(deps: LabAgentsDependencies) -> dict[str, Any]:
    """Un giro del decisore, dove gira il planner e se il laboratorio non è in pausa."""
    from limen.core import lab_control

    if not deps.settings.lab.planner_allowed:
        return {"status": "skipped", "reason": "LAB__PLANNER_ALLOWED=false"}
    if await lab_control.is_paused():
        log.info("lab.decider.in_pausa")
        return {"status": "skipped", "reason": "laboratorio in pausa"}
    report = await Decider(deps, ld.config()).run_steps()
    return report.as_metrics()


__all__ = ["ROLE", "STEPS", "Decider", "Report", "run_lab_decider"]
