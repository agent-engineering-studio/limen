"""Il decisore AI del laboratorio: il job ``limen-lab-decider`` di ``lab-agents``.

La SPA non ha utenti (epica #69), quindi le decisioni che aspettavano una
persona le prende l'AI, e le ricorda (migrazione 131). Per ogni soggetto in
attesa, in quest'ordine:

1. **il gate deterministico**, quello che già esiste: il ricontrollo di
   :func:`limen.cli.lab_proposte.recheck`, la revisione di
   :mod:`limen.core.lab_review` con la decisione GO,
   :func:`limen.cli.lab_params.evaluate` (``parameter_promotion.decide``).
   Un gate fallito è un rifiuto (``reject``/``no_go``) senza chiamare il modello;
2. **il modello**, solo se il gate passa o non c'è, con le decisioni passate
   e il loro esito nel prompt (:func:`limen.core.lab_decider.select_memory`);
3. **l'esecuzione** con le funzioni dell'operatore (``lab proposals accept``,
   ``lab decidi``, ``lab params approve``), attore ``ai-decider:<modello>``,
   e la riga in ``lab_ai_decisions``.

Il modello non tocca mai punteggi né allerte; il V1 resta il ripiego. Con il
tetto mensile raggiunto (``BudgetExceededError``, di cui ``BudgetSuperatoError``
è la forma di Limen) il giro si ferma: nessuna decisione del modello. Le
versioni di parametri si attivano solo con ``LAB__APPLY``. Una persona può
sempre intervenire da terminale: il decisore lavora solo su ciò che è ancora
in attesa.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from limen_agents.llm.budget import BudgetExceededError

from limen.core import lab_decider as ld
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.lab_agents.dependencies import LabAgentsDependencies

log = get_logger(__name__)

#: Il ruolo LLM del decisore (``LLM__MODELS__DECIDER``) e l'origine in ``spesa_llm``.
ROLE = "Decider"


#: I passi di un giro: prima i parametri (il soggetto più delicato), poi gli
#: esperimenti, poi le proposte, che dalle chiamate rimaste prendono il resto.
STEPS = ("parameter_versions", "experiments", "proposals")


class _BudgetReachedError(Exception):
    """Il tetto mensile è raggiunto: il giro si ferma."""


@dataclass(slots=True)
class Report:
    decided: list[dict[str, Any]] = field(default_factory=list)
    llm_calls: int = 0
    skipped: list[str] = field(default_factory=list)
    outcomes: dict[str, int] = field(default_factory=dict)
    budget_reached: bool = False

    def as_metrics(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "decided": len(self.decided),
            "gate_decisions": sum(1 for d in self.decided if d["model"] is None),
            "llm_calls": self.llm_calls,
            "skipped": self.skipped,
            "outcomes": self.outcomes,
            "budget_reached": self.budget_reached,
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


class Decider:
    """Un giro del decisore: soggetti in attesa, gate, modello, esecuzione, registro."""

    def __init__(self, deps: LabAgentsDependencies, cfg: ld.DeciderConfig) -> None:
        self.deps = deps
        self.cfg = cfg
        self.report = Report()
        self._client: Any = None
        self._client_failed = False
        self._memory: list[ld.PastDecision] = []

    async def _record(
        self,
        subject: ld.Subject,
        decision: str,
        rationale: str,
        *,
        gate_passed: bool | None,
        evidence: dict[str, Any] | None = None,
        verdict: ld.Verdict | None = None,
        model: str | None = None,
        spend_id: int | None = None,
    ) -> None:
        from limen.data.repos import lab_ai_decisions_repo as repo

        new_id = await repo.record(
            repo.NewDecision(
                subject_kind=subject.kind,
                subject_id=subject.id,
                subject_label=subject.label,
                decision=decision,
                rationale_it=rationale,
                actor=ld.actor(model),
                hazard=subject.hazard,
                region=subject.region,
                evidence=evidence or dict(subject.facts),
                gate_passed=gate_passed,
                confidence=None if verdict is None else verdict.confidence,
                model=model,
                llm_spend_id=spend_id,
            )
        )
        if new_id is not None:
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
            recorded=new_id is not None,
        )

    async def _ask(self, subject: ld.Subject) -> tuple[ld.Verdict, str, int | None] | None:
        """La scelta del modello; ``None`` se non c'è (tetto delle chiamate, guasto, risposta)."""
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
            raise _BudgetReachedError(str(exc)) from exc
        except Exception as exc:  # fornitore, rete: nessuna decisione, si riprova al giro dopo
            log.warning(
                "lab.decider.call_error",
                kind=subject.kind,
                subject=subject.id,
                error=f"{type(exc).__name__}: {exc}",
            )
            return None
        model = str(
            getattr(self._client, "effective_model", None)
            or getattr(self._client, "model", "")
            or ROLE
        )
        try:
            verdict = ld.parse_verdict(str(text), subject.kind, self.cfg)
        except ld.InvalidVerdictError as exc:
            log.warning("lab.decider.invalid_verdict", subject=subject.id, error=str(exc))
            return None
        try:
            spend_id = await repo.latest_spend_id(ROLE, since)
        except Exception:
            spend_id = None
        return verdict, model, spend_id

    # --- proposte del planner -------------------------------------------------

    async def proposals(self) -> None:
        from limen.cli import lab_proposte
        from limen.core import lab_broker
        from limen.data.repos import lab_ai_decisions_repo
        from limen.data.repos import lab_proposte_repo as repo

        cap = lab_broker.policy().max_enqueued_per_day
        accepted = await lab_ai_decisions_repo.accepted_today()
        today = datetime.now(UTC).date()
        for p in [x for x in await repo.lista(1000) if x.stato == "proposta"]:
            subject = ld.Subject(
                kind="planner_proposal",
                id=p.id,
                label=p.nome,
                hazard=p.hazard,
                region=_region(p.comando, p.parametri),
                facts={
                    "command": p.comando,
                    "parameters": p.parametri,
                    "hypothesis": p.ipotesi,
                    "evidence_refs": list(p.prove),
                    "proposed_by": p.modello,
                    "created_at": p.creata_at.isoformat(),
                },
            )
            reasons = await lab_proposte.recheck(p, today)
            if reasons:
                why = "; ".join(reasons)
                if await repo.rifiuta(p.id, da=ld.GATE_ACTOR, motivo=why):
                    await self._record(
                        subject, "reject", f"Il ricontrollo la ferma: {why}.", gate_passed=False
                    )
                continue
            if accepted >= cap:
                self.report.skipped.append(f"planner_proposal:{p.id} (tetto giornaliero)")
                continue
            asked = await self._ask(subject)
            if asked is None:
                continue
            verdict, model, spend_id = asked
            who = ld.actor(model)
            if verdict.decision == "accept":
                eid, message = await lab_proposte.accept(p.id, da=who, today=today)
                if eid is None:
                    log.info("lab.decider.accept_refused", proposal=p.id, message=message)
                    continue
                accepted += 1
                await self._record(
                    subject,
                    "accept",
                    verdict.rationale_it,
                    gate_passed=None,
                    evidence={**subject.facts, "experiment_id": eid},
                    verdict=verdict,
                    model=model,
                    spend_id=spend_id,
                )
            elif await repo.rifiuta(p.id, da=who, motivo=verdict.rationale_it):
                await self._record(
                    subject,
                    "reject",
                    verdict.rationale_it,
                    gate_passed=None,
                    verdict=verdict,
                    model=model,
                    spend_id=spend_id,
                )

    # --- esperimenti finiti ---------------------------------------------------

    async def experiments(self) -> None:
        from limen.cli import lab_azioni
        from limen.core import lab_review
        from limen.data.repos import esperimenti_repo
        from limen.data.repos import lab_ai_decisions_repo as repo

        ecfg = self.cfg.experiments
        for eid in await repo.pending_experiments(ecfg.max_age_days):
            e = await esperimenti_repo.dettaglio(eid)
            # Una misura senza gate dichiarato non chiede un GO/NO-GO.
            if e is None or not lab_review.declares_gate(e.metriche):
                continue
            material = await esperimenti_repo.review_material(eid)
            if material is None:
                continue
            try:
                doc = lab_review.review(material, decision="GO", now=datetime.now(UTC))
            except lab_review.NotReviewableError:
                continue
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
                    "metrics": _scalars(e.metriche, ecfg.max_metric_values),
                    "review": items,
                },
            )
            failing = doc["blocking_failures"]
            if failing:
                notes = "; ".join(
                    f"{i['id']}: {i['note']}" for i in items if i["id"] in set(failing)
                )
                why = f"Gate della revisione non superato per un GO ({notes})."
                # Un NO-GO non cambia niente: si registra anche con voci bloccanti fallite.
                esito = await lab_azioni.decidi(e.id, "NO-GO", why, force=True, actor=ld.GATE_ACTOR)
                if esito.ok:
                    await self._record(subject, "no_go", why, gate_passed=False)
                continue
            asked = await self._ask(subject)
            if asked is None:
                continue
            verdict, model, spend_id = asked
            label = "GO" if verdict.decision == "go" else "NO-GO"
            esito = await lab_azioni.decidi(
                e.id, label, verdict.rationale_it, force=False, actor=ld.actor(model)
            )
            if not esito.ok:
                log.warning("lab.decider.decide_refused", experiment=e.id, error=esito.error)
                continue
            await self._record(
                subject,
                verdict.decision,
                verdict.rationale_it,
                gate_passed=True,
                verdict=verdict,
                model=model,
                spend_id=spend_id,
            )

    # --- versioni di parametri ------------------------------------------------

    async def parameter_versions(self) -> None:
        from limen.cli import lab_azioni, lab_params
        from limen.core import parameter_promotion as pp
        from limen.data.repos import lab_parameters_repo as params_repo

        if not self.deps.settings.lab.apply:
            self.report.skipped.append("parameter_version (LAB__APPLY=false)")
            return
        for hazard in HazardType:
            for v in await params_repo.proposed(hazard.value, lab_params.KIND):
                evidence = await lab_params.latest_evidence(v)
                decision, current = await lab_params.evaluate(
                    v, apply_switch=True, evidence=evidence
                )
                if decision.action == "hold":
                    continue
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
                )
                if decision.action == "reject":
                    why = "La policy la rifiuta: " + "; ".join(decision.reasons) + "."
                    await params_repo.record(v, decision, actor=ld.GATE_ACTOR)
                    await self._record(subject, "reject", why, gate_passed=False)
                    continue
                asked = await self._ask(subject)
                if asked is None:
                    continue
                verdict, model, spend_id = asked
                who = ld.actor(model)
                if verdict.decision == "activate":
                    esito = await lab_azioni.params_approve(v.id, verdict.rationale_it, who)
                    if not esito.ok:
                        log.warning(
                            "lab.decider.activation_refused",
                            version=v.id,
                            message=esito.message,
                            error=esito.error,
                        )
                        continue
                else:
                    await params_repo.record(
                        v,
                        pp.Decision(
                            "reject", (verdict.rationale_it,), dry_run=False, checks=decision.checks
                        ),
                        actor=who,
                    )
                await self._record(
                    subject,
                    verdict.decision,
                    verdict.rationale_it,
                    gate_passed=True,
                    verdict=verdict,
                    model=model,
                    spend_id=spend_id,
                )

    # --- esiti ----------------------------------------------------------------

    async def outcomes(self) -> None:
        from limen.data.repos import lab_ai_decisions_repo as repo

        now = datetime.now(UTC)
        for pending in await repo.pending_outcomes():
            found = ld.outcome_of(pending.item, now=now, cfg=self.cfg)
            if found is None:
                continue
            outcome, note = found
            if await repo.set_outcome(pending.id, outcome, note):
                self.report.outcomes[outcome] = self.report.outcomes.get(outcome, 0) + 1

    async def run_steps(self, steps: tuple[str, ...] = STEPS) -> Report:
        """Gli esiti, poi i soggetti dei passi dati, in quell'ordine."""
        from limen.data.repos import lab_ai_decisions_repo as repo

        # Prima gli esiti: la memoria del giro li vede già.
        await self.outcomes()
        self._memory = await repo.memory_pool(self.cfg.memory.pool)
        try:
            for step in steps:
                await getattr(self, step)()
        except _BudgetReachedError as exc:
            self.report.budget_reached = True
            log.warning("lab.decider.budget_reached", error=str(exc))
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
