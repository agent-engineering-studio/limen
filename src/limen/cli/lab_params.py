"""Promozione dei parametri del laboratorio: proposta, decisione, rollback (#880).

``consider_experiment`` gira nel runner a fine corsa. Per una ricerca finita
(``tune-alert-rule``) registra la regola migliore come proposta, con il
verdetto del gate sul periodo di prova; per una misura prospettica finita
(``prospective-shadow``, #876) riprende le proposte aperte che ha misurato.
In entrambi i casi applica la policy con l'ultima evidenza prospettica della
proposta (senza, resta in attesa):

- con ``LAB__APPLY=false`` (default) la decisione è solo registrata, in prova;
- con ``LAB__APPLY=true`` una decisione ``activate`` diventa attiva, con un
  compare-and-swap sulla versione attiva.

L'operatore ha tre comandi: ``limen lab params list``, ``approve ID`` (la sua
autorizzazione esplicita: attiva anche con l'interruttore spento, ma solo se
la policy dice ``activate``) e ``rollback --hazard H`` (il kill switch:
toglie la versione attiva e rimette la precedente).
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from typing import Any

from limen.core import parameter_promotion as pp
from limen.core.lab_control import Esito
from limen.core.logging import get_logger
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_parameters_repo as params_repo
from limen.data.repos import lab_prospective_repo as evidence_repo

log = get_logger(__name__)

KIND = "alert_rule"
#: L'attore del runner nel registro dei parametri. Le sue decisioni finiscono
#: anche in `lab_ai_decisions` (131), come `lab-runner:gate`.
RUNNER = "lab"
PROSPECTIVE_COMMAND = "prospective-shadow"
#: Il codice di :func:`approve` quando il database ha chiuso la proposta (135):
#: non c'è più niente da attivare né da tenere in attesa.
DB_REJECTED = 3


def proposal_from_metrics(
    experiment: repo.Esperimento,
) -> tuple[str, dict[str, Any], dict[str, Any] | None] | None:
    """Pericolo misurato, regola migliore e gate sulla prova di una ricerca; ``None`` se non c'è.

    Il pericolo è quello che la ricerca ha misurato (``metriche["hazard"]``),
    non l'etichetta della riga in coda: le due possono non coincidere.

    La regola porta la soglia con cui il gate l'ha letta (``cutoff_rule``,
    arrotondata a due decimali): il GO vale per regola **e** soglia, e senza
    la soglia la produzione userebbe quella dello YAML, che il gate non ha
    visto. Senza soglia, o con una soglia fuori dai limiti, niente proposta."""
    m = experiment.metriche or {}
    best = m.get("best")
    if experiment.comando != "tune-alert-rule" or not best or not m.get("hazard"):
        return None
    gate = m.get("gate_on_test")
    cutoff = (gate or {}).get("cutoff_rule")
    params = dict(best["candidate"])
    if not isinstance(cutoff, int | float) or isinstance(cutoff, bool):
        log.warning("lab.params.no_cutoff", esperimento=experiment.id)
        return None
    params["cutoff"] = round(float(cutoff), 2)
    if violations := pp.check_limits(KIND, params, pp.policy(), hazard=str(m["hazard"])):
        log.warning("lab.params.cutoff_out_of_limits", esperimento=experiment.id, why=violations)
        return None
    return str(m["hazard"]), params, gate


async def latest_evidence(version: params_repo.ParameterVersion) -> pp.ProspectiveEvidence | None:
    """L'ultima evidenza della proposta, solo se misurata contro la versione attiva di adesso."""
    current = await params_repo.active(version.hazard, version.kind)
    return await evidence_repo.latest(version.id, None if current is None else current.id)


async def _consider_prospective(experiment: repo.Esperimento, *, apply_switch: bool) -> None:
    m = experiment.metriche or {}
    hazard = m.get("hazard")
    measured = set(m.get("versions") or [])
    if not hazard or not measured:
        return
    for version in await params_repo.proposed(str(hazard), KIND):
        if version.id not in measured:
            continue
        try:
            await _decide_and_apply(
                version,
                apply_switch=apply_switch,
                actor=RUNNER,
                evidence=await latest_evidence(version),
            )
        except params_repo.ActivationRejectedError:
            continue
        except Exception:
            log.exception(
                "lab.params.consider_failed", esperimento=experiment.id, version=version.id
            )


async def evaluate(
    version: params_repo.ParameterVersion,
    *,
    apply_switch: bool,
    evidence: pp.ProspectiveEvidence | None,
) -> tuple[pp.Decision, params_repo.ParameterVersion | None]:
    """La decisione della policy sulla proposta e la versione attiva di adesso. Non scrive."""
    current = await params_repo.active(version.hazard, version.kind)
    decision = pp.decide(
        pp.Proposal(
            hazard=version.hazard,
            kind=version.kind,
            params=version.params,
            gate_outcome=(version.gate or {}).get("outcome"),
            proposed_at=version.created_at,
        ),
        active_params=None if current is None else current.params,
        last_change_at=await params_repo.last_change_at(version.hazard, version.kind),
        evidence=evidence,
        apply_switch=apply_switch,
        now=datetime.now(UTC),
        p=pp.policy(),
    )
    return decision, current


async def limits_aligned() -> bool:
    """Se ``lab_parameter_limits`` (135) dice gli stessi limiti dello YAML di questo codice."""
    return set(await params_repo.limits()) == set(pp.limit_rows(pp.policy()))


async def _decide_and_apply(
    version: params_repo.ParameterVersion,
    *,
    apply_switch: bool,
    actor: str,
    evidence: pp.ProspectiveEvidence | None,
) -> pp.Decision:
    decision, current = await evaluate(version, apply_switch=apply_switch, evidence=evidence)
    if decision.action == "activate" and apply_switch and not await limits_aligned():
        # Il database chiuderebbe per sempre una proposta che lo YAML di qui
        # ammette (o rifiuterebbe tutto, senza limiti): si aspetta il sync.
        decision = pp.Decision(
            "hold", ("limiti del database non allineati allo YAML",), False, decision.checks
        )
    if decision.action == "activate" and apply_switch:
        try:
            await params_repo.activate(
                version,
                expected_active_id=None if current is None else current.id,
                actor=actor,
                checks=decision.checks,
            )
        except params_repo.ActivationRejectedError as exc:
            # Fuori dai limiti tipizzati del database (135): la funzione ha già chiuso
            # la proposta e scritto il suo audit `reject`.
            log.warning("lab.params.activation_rejected", version=version.id, error=str(exc))
            if actor == RUNNER:
                await _remember(
                    version,
                    "reject",
                    f"Rifiutata dal database: {exc}.",
                    gate_passed=False,
                    decision=decision,
                )
            raise
        except params_repo.ActivationRefusedError as exc:
            # Il database ha detto no (gate, prova prospettica o aggregazione): resta in
            # attesa, e l'audit lo dice, non solo il log.
            await params_repo.record(
                version,
                pp.Decision(
                    "hold",
                    (f"attivazione rifiutata dal database: {exc}",),
                    dry_run=False,
                    checks=decision.checks,
                ),
                actor=actor,
            )
            log.warning("lab.params.activation_refused", version=version.id, error=str(exc))
            if actor == RUNNER:
                await _remember(
                    version,
                    "hold",
                    f"Attivazione rifiutata dal database: {exc}.",
                    gate_passed=False,
                    decision=decision,
                )
            raise
        log.warning(
            "lab.params.activated",
            version=version.id,
            hazard=version.hazard,
            params=version.params,
            actor=actor,
        )
        if actor == RUNNER:
            await _remember(
                version,
                "activate",
                "La policy la attiva: limiti, gate GO, cadenza e prova prospettica superati.",
                gate_passed=True,
                decision=decision,
            )
    else:
        await params_repo.record(version, decision, actor=actor)
        log.info(
            "lab.params.decision",
            version=version.id,
            action=decision.action,
            dry_run=decision.dry_run,
            reasons=list(decision.reasons),
        )
        if actor == RUNNER:
            await _remember(version, *_runner_rationale(decision), decision=decision)
    return decision


def version_label(v: params_repo.ParameterVersion) -> str:
    """L'etichetta di una versione in `lab_ai_decisions`."""
    return f"{v.hazard} {v.kind} #{v.id}"


def _runner_rationale(decision: pp.Decision) -> tuple[str, str, bool]:
    """(decisione, perché, gate superato) di una decisione del runner non eseguita."""
    reasons = ", ".join(decision.reasons)
    if decision.action == "reject":
        return "reject", f"La policy la rifiuta: {reasons}.", False
    if decision.action == "activate":
        return "hold", "Supera la policy, ma LAB__APPLY è spento: resta in prova.", True
    return "hold", f"In attesa: controlli non ancora superati ({reasons}).", False


async def _remember(
    version: params_repo.ParameterVersion,
    choice: str,
    rationale: str,
    gate_passed: bool,
    *,
    decision: pp.Decision,
) -> None:
    """La decisione del runner in `lab_ai_decisions`: memoria e cronologia la vedono.

    Passa da ``lab_ai_decisions_runner`` (131), che fissa l'attore
    ``lab-runner:gate``. Un errore qui non ferma il runner: la decisione è già
    nell'audit dei parametri."""
    from limen.data.repos import lab_ai_decisions_repo as ai_repo

    try:
        await ai_repo.record_runner(
            version.id,
            choice,
            rationale,
            {
                "params": version.params,
                "benchmark_gate": version.gate,
                "policy_checks": dict(decision.checks),
                "reasons": list(decision.reasons),
                "dry_run": decision.dry_run,
            },
            gate_passed,
        )
    except Exception:
        log.exception("lab.params.remember_failed", version=version.id, decision=choice)


async def consider_experiment(experiment_id: int, *, apply_switch: bool) -> None:
    """Dopo una corsa finita: la proposta e la decisione.

    Non solleva: il runner continua, e un errore lascia la proposta non
    registrata, cioè niente di attivo (la direzione prudente)."""
    try:
        experiment = await repo.dettaglio(experiment_id)
        if experiment is not None and experiment.comando == PROSPECTIVE_COMMAND:
            await _consider_prospective(experiment, apply_switch=apply_switch)
            return
        found = None if experiment is None else proposal_from_metrics(experiment)
        if experiment is None or found is None:
            return
        hazard, params, gate = found
        if experiment.hazard_type not in (None, hazard):
            log.warning(
                "lab.params.hazard_mismatch",
                esperimento=experiment.id,
                riga=experiment.hazard_type,
                misurato=hazard,
            )
        version = await params_repo.propose(
            hazard,
            KIND,
            params,
            source_experiment_id=experiment.id,
            gate=gate,
            actor=RUNNER,
        )
        if version.status != "proposed":
            return
        # Appena proposta non ha ancora una prova prospettica (#876): la
        # policy la tiene in attesa, finché la misura settimanale non la porta.
        await _decide_and_apply(
            version,
            apply_switch=apply_switch,
            actor=RUNNER,
            evidence=await latest_evidence(version),
        )
    except Exception:
        log.exception("lab.params.consider_failed", esperimento=experiment_id)


def _line(v: params_repo.ParameterVersion) -> str:
    gate = (v.gate or {}).get("outcome", "—")
    return (
        f"{v.id:>4}  {v.hazard:<9} {v.kind:<10} {v.status:<11} gate {gate:<13} "
        f"{json.dumps(v.params, sort_keys=True)}  (esperimento {v.source_experiment_id})\n"
    )


async def approve(version_id: int, note: str, actor: str) -> Esito:
    """L'autorizzazione dell'operatore: attiva la proposta se la policy lo permette."""
    found = [v for v in await params_repo.versions(1000) if v.id == version_id]
    if not found or found[0].status != "proposed":
        return Esito(1, "Non è una proposta aperta.")
    try:
        decision = await _decide_and_apply(
            found[0],
            apply_switch=True,
            actor=f"{actor}: {note}",
            evidence=await latest_evidence(found[0]),
        )
    except params_repo.ActivationRejectedError as exc:
        return Esito(DB_REJECTED, error=f"Non attivata: {exc}")
    except (params_repo.ActiveVersionChangedError, params_repo.ActivationRefusedError) as exc:
        return Esito(1, error=f"Non attivata: {exc}")
    if decision.action == "activate":
        return Esito(0, "Attivata.")
    return Esito(1, f"Non attivata ({decision.action}): {', '.join(decision.reasons)}")


async def rollback(hazard: str, reason: str, actor: str) -> Esito:
    """Il kill switch: toglie la versione attiva."""
    restored = await params_repo.rollback(hazard, KIND, reasons=[reason], actor=actor)
    return Esito(0, f"Rollback fatto: attiva {restored or 'nessuna (valori di oggi)'}.")


async def run(args: Any) -> int:
    from limen.cli import lab_azioni
    from limen.data.db import close_pool, init_pool

    await init_pool()
    try:
        if args.params_action == "list":
            versions = await params_repo.versions()
            sys.stdout.write("".join(_line(v) for v in versions) or "Nessuna versione.\n")
            return 0
        if args.params_action == "approve":
            esito = await lab_azioni.params_approve(args.id, args.note, lab_azioni.cli_actor())
        elif args.params_action == "rollback":
            esito = await lab_azioni.params_rollback(
                args.hazard, args.reason, lab_azioni.cli_actor()
            )
        else:
            return 2
        sys.stdout.write((esito.message or esito.error) + "\n")
        return esito.code
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    params = lab_actions.add_parser(
        "params", help="registro dei parametri del laboratorio: proposte, attive, rollback (#880)"
    )
    actions = params.add_subparsers(dest="params_action", required=True)
    actions.add_parser("list", help="le versioni registrate, la più recente prima")
    ap = actions.add_parser(
        "approve", help="l'autorizzazione dell'operatore: attiva se la policy lo permette"
    )
    ap.add_argument("id", type=int)
    ap.add_argument("--note", required=True, help="chi autorizza e perché")
    rb = actions.add_parser("rollback", help="il kill switch: toglie la versione attiva")
    rb.add_argument("--hazard", required=True, choices=["landslide", "flood", "wildfire"])
    rb.add_argument("--reason", required=True)


__all__ = [
    "KIND",
    "PROSPECTIVE_COMMAND",
    "RUNNER",
    "add_parser",
    "consider_experiment",
    "evaluate",
    "latest_evidence",
    "proposal_from_metrics",
    "run",
    "version_label",
]
