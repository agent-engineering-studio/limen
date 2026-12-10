"""``limen lab plan`` — il planner del laboratorio (#870 parte 2).

Una sessione: il modello (ruolo ``Planner``, attraverso il gateway e il tetto
mensile) legge le prove in sola lettura (:func:`limen.core.lab_planner.evidence_of`)
e propone misure; il Supervisor di limen-agents e il broker di Limen le
filtrano; le valide finiscono in ``lab_proposte``. Con ``--baseline`` propone
invece la baseline senza AI, per il confronto. ``--compare`` stampa il
confronto fra i due.

Se il modello non risponde (fornitore giù, budget finito) la sessione finisce
nel fallback e nessuna misura nuova entra: il laboratorio segue il programma
statico. Dopo ``breaker.failures`` sessioni così il modello non viene più
chiamato per ``breaker.cooldown_hours``.

Gira dove c'è il gateway LLM (``docker exec limen-lab-agents limen lab plan``,
e ogni giorno il job ``limen-lab-planner``): il container del laboratorio non
ha chiavi.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.core import lab_broker, lab_objectives, lab_planner
from limen.core.logging import get_logger

log = get_logger(__name__)


async def _sealed_from(hazard: str) -> date | None:
    from limen.data.repos import lab_holdout_repo

    starts = [
        h.starts_on for h in await lab_holdout_repo.open_holdouts() if h.hazard_type == hazard
    ]
    return min(starts) if starts else None


async def _finished_runs() -> list[lab_planner.FinishedRun]:
    from limen.data.repos import esperimenti_repo

    return [
        lab_planner.FinishedRun(
            e.id, e.hazard_type, e.comando, e.parametri, e.argomenti, e.metriche
        )
        for e in await esperimenti_repo.lista(1000)
        if e.stato == "finito"
    ]


def _report(rep: Any) -> dict[str, Any]:
    return {
        "registered": rep.registered,
        "enqueued": rep.enqueued,
        "rejected": [{"hypothesis": h, "reasons": m} for h, m in rep.rejected],
        "duplicates": rep.duplicates,
        "over_cap": rep.over_budget,
    }


def _counts(rep: Any) -> dict[str, Any]:
    return {
        "registered": rep.registered,
        "enqueued": rep.enqueued,
        "rejected": len(rep.rejected),
        "duplicates": len(rep.duplicates),
        "over_cap": rep.over_budget,
    }


async def session(hazard: str, *, baseline: bool, now: datetime | None = None) -> dict[str, Any]:
    """Una sessione del planner o della baseline; quello che è successo, come dizionario."""
    from limen.cli import lab_proposte
    from limen.data.repos import lab_planner_sessions_repo as sessions

    current = now or datetime.now(UTC)
    today = current.date()
    p = lab_broker.policy()
    sealed_from = await _sealed_from(hazard)
    scope = dataclasses.replace(
        lab_broker.scope_for(hazard, today, sealed_from, p),
        max_proposals=p.planner.max_proposals,
    )
    if baseline:
        plan = lab_planner.baseline_plan(scope, p)
        rep = await lab_proposte.submit(
            plan, hazard=hazard, today=today, sealed_from=sealed_from, modello=lab_planner.BASELINE
        )
        sid = await sessions.record(
            hazard=hazard,
            proposer="baseline",
            model=lab_planner.BASELINE,
            outcome="ok",
            requests=len(plan.requests),
            **_counts(rep),
        )
        return {"session": sid, "outcome": "ok", **_report(rep)}

    recent = await sessions.recent_model_sessions(p.planner.breaker.failures)
    if lab_planner.breaker_open(recent, current, p):
        sid = await sessions.record(
            hazard=hazard,
            proposer="model",
            model=None,
            outcome="skipped",
            errors=["circuit breaker aperto: segue il programma statico"],
        )
        log.warning("lab.planner.breaker_open", hazard=hazard)
        return {"session": sid, "outcome": "skipped", "reason": "circuit breaker aperto"}

    evidence = lab_planner.evidence_of(
        await _finished_runs(), hazard=hazard, sealed_from=sealed_from, today=today, p=p
    )
    if not evidence or not scope.parameters or scope.end < scope.start:
        reason = "nessuna prova" if not evidence else "niente da proporre nello scope"
        sid = await sessions.record(
            hazard=hazard, proposer="model", model=None, outcome="skipped", errors=[reason]
        )
        return {"session": sid, "outcome": "skipped", "reason": reason}

    # Le sessioni contano le prove delle corse; gli obiettivi si aggiungono a parte.
    n_evidence = len(evidence)
    # Gli obiettivi dalle sole corse prima del sigillo: la verifica di produzione resta fuori.
    evidence = lab_planner.with_objectives(
        evidence,
        await lab_objectives.finished_runs(),
        hazard,
        sealed_from=sealed_from,
        today=today,
    )

    from limen_agents.research import propose

    from limen.agents.llm_factory.resolver import resolve_llm_factory

    model: str | None = None
    try:
        client = resolve_llm_factory().create("Planner")
        model = str(getattr(client, "model", "") or "") or None
        outcome = await propose(
            client,
            lab_planner.question_for(hazard, p),
            scope,
            evidence=evidence,
            max_tokens=p.planner.max_tokens,
        )
        # Il modello che ha risposto davvero: dietro un nome del gateway può
        # esserci un fallback (#870). I client senza gateway rispondono con
        # il modello chiesto.
        model = str(getattr(client, "effective_model", None) or "") or model
    except Exception as exc:  # qualunque guasto del fornitore: fallback, mai un'eccezione
        log.warning(
            "lab.planner.call_error",
            hazard=hazard,
            error=sessions.public_error(f"{type(exc).__name__}: {exc}"),
        )
        sid = await sessions.record(
            hazard=hazard,
            proposer="model",
            model=model,
            outcome="call_error",
            errors=[f"call: {type(exc).__name__}: {exc}"],
            evidence=n_evidence,
        )
        return {"session": sid, "outcome": "call_error"}

    result = lab_planner.session_outcome(outcome)
    try:
        rep = await lab_proposte.submit(
            outcome, hazard=hazard, today=today, sealed_from=sealed_from, modello=model
        )
    except Exception as exc:
        # La chiamata è già pagata: la sessione resta, poi l'errore sale.
        await sessions.record(
            hazard=hazard,
            proposer="model",
            model=model,
            outcome="fallback",
            mode=outcome.mode,
            attempts=outcome.attempts,
            errors=[*outcome.errors, f"submit: {type(exc).__name__}: {exc}"],
            evidence=n_evidence,
            requests=len(outcome.requests),
        )
        raise
    sid = await sessions.record(
        hazard=hazard,
        proposer="model",
        model=model,
        outcome=result,
        mode=outcome.mode,
        attempts=outcome.attempts,
        errors=outcome.errors,
        evidence=n_evidence,
        requests=len(outcome.requests),
        **_counts(rep),
    )
    return {"session": sid, "outcome": result, "model": model, **_report(rep)}


async def refusal() -> str | None:
    """Perché il planner non può girare qui; ``None`` se può."""
    from limen.config.settings import get_settings

    if not get_settings().lab.planner_allowed:
        return (
            "il planner non gira in questo container (LAB__PLANNER_ALLOWED=false): usa lab-agents"
        )
    return None


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool
    from limen.data.repos import lab_planner_sessions_repo as sessions

    await init_pool()
    try:
        if not args.compare and (motivo := await refusal()):
            log.error("lab.planner.refused", reason=motivo)
            sys.stderr.write(motivo + "\n")
            return 1
        if args.compare:
            since = None if args.days is None else datetime.now(UTC) - timedelta(days=args.days)
            out: Any = await sessions.compare(since)
        else:
            out = await session(args.hazard, baseline=args.baseline)
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n")
        return 0
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "plan",
        help="il planner propone misure (o la baseline senza AI); --compare fra i due (#870)",
    )
    pr.add_argument("--hazard", choices=("landslide", "flood", "wildfire"), default="landslide")
    pr.add_argument("--baseline", action="store_true", help="la baseline senza AI, non il modello")
    pr.add_argument("--compare", action="store_true", help="il confronto, senza proporre")
    pr.add_argument("--days", type=int, default=None, help="solo gli ultimi N giorni")


__all__ = ["add_parser", "refusal", "run", "session"]
