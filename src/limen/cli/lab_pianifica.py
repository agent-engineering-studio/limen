"""``limen lab pianifica`` — il planner del laboratorio (#870 parte 2).

Una sessione: il modello (ruolo ``Planner``, attraverso il gateway e il tetto
mensile) legge le prove in sola lettura (:func:`limen.core.lab_planner.evidence_of`)
e propone misure; il Supervisor di limen-agents e il broker di Limen le
filtrano; le valide finiscono in ``lab_proposte``. Con ``--baseline`` propone
invece la baseline senza AI, per il confronto. ``--confronto`` stampa il
confronto fra i due.

Se il modello non risponde (fornitore giù, budget finito) la sessione finisce
nel fallback e nessuna misura nuova entra: il laboratorio segue il programma
statico. Dopo ``breaker.failures`` sessioni così il modello non viene più
chiamato per ``breaker.cooldown_hours``.

Gira dove c'è il gateway LLM (``docker exec limen-worker limen lab pianifica``):
il container del laboratorio non ha chiavi.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.core import lab_broker, lab_planner
from limen.core.logging import get_logger

log = get_logger(__name__)


async def _sealed_from(hazard: str) -> date | None:
    from limen.data.repos import lab_holdout_repo

    inizi = [h.starts_on for h in await lab_holdout_repo.open_holdouts() if h.hazard_type == hazard]
    return min(inizi) if inizi else None


async def _finished_runs() -> list[lab_planner.FinishedRun]:
    from limen.data.repos import esperimenti_repo

    return [
        lab_planner.FinishedRun(
            e.id, e.hazard_type, e.comando, e.parametri, e.argomenti, e.metriche
        )
        for e in await esperimenti_repo.lista(1000)
        if e.stato == "finito"
    ]


async def session(hazard: str, *, baseline: bool, now: datetime | None = None) -> dict[str, Any]:
    """Una sessione del planner o della baseline; quello che è successo, come dizionario."""
    from limen.cli import lab_proposte
    from limen.data.repos import lab_pianificazioni_repo as sessioni

    adesso = now or datetime.now(UTC)
    today = adesso.date()
    p = lab_broker.policy()
    sealed_from = await _sealed_from(hazard)
    scope = dataclasses.replace(
        lab_broker.scope_for(hazard, today, sealed_from, p),
        max_proposals=p.planner.max_proposals,
    )
    if baseline:
        outcome = lab_planner.baseline_plan(scope, p)
        rep = await lab_proposte.submit(
            outcome,
            hazard=hazard,
            today=today,
            sealed_from=sealed_from,
            modello=lab_planner.BASELINE,
        )
        sid = await sessioni.registra(
            hazard=hazard,
            proponente="baseline",
            modello=lab_planner.BASELINE,
            esito="ok",
            richieste=len(outcome.requests),
            registrate=rep.registered,
            in_coda=rep.enqueued,
            rifiutate=len(rep.rejected),
            doppioni=len(rep.duplicates),
            oltre_il_tetto=rep.over_budget,
        )
        return {"sessione": sid, "esito": "ok", **_report(rep)}

    if lab_planner.breaker_open(await sessioni.recenti_del_modello(), adesso, p):
        sid = await sessioni.registra(
            hazard=hazard,
            proponente="modello",
            modello=None,
            esito="saltata",
            errori=["circuit breaker aperto: segue il programma statico"],
        )
        log.warning("lab.planner.breaker_aperto", hazard=hazard)
        return {"sessione": sid, "esito": "saltata", "motivo": "circuit breaker aperto"}

    evidence = lab_planner.evidence_of(
        await _finished_runs(), hazard=hazard, sealed_from=sealed_from, today=today, p=p
    )
    if not evidence or not scope.parameters or scope.end < scope.start:
        motivo = "nessuna prova" if not evidence else "niente da proporre nello scope"
        sid = await sessioni.registra(
            hazard=hazard, proponente="modello", modello=None, esito="saltata", errori=[motivo]
        )
        return {"sessione": sid, "esito": "saltata", "motivo": motivo}

    from limen_agents.research import propose

    from limen.agents.llm_factory.resolver import resolve_llm_factory

    modello: str | None = None
    try:
        client = resolve_llm_factory().create("Planner")
        modello = str(getattr(client, "model", "") or "") or None
        outcome = await propose(
            client,
            p.planner.questions.get(hazard, ""),
            scope,
            evidence=evidence,
            max_tokens=p.planner.max_tokens,
        )
    except Exception as exc:  # qualunque guasto del fornitore: fallback, mai un'eccezione
        log.warning("lab.planner.errore", hazard=hazard, error=str(exc)[:300])
        sid = await sessioni.registra(
            hazard=hazard,
            proponente="modello",
            modello=modello,
            esito="errore_chiamata",
            errori=[f"call: {type(exc).__name__}: {exc}"],
            prove=len(evidence),
        )
        return {"sessione": sid, "esito": "errore_chiamata"}

    esito = lab_planner.session_outcome(outcome)
    rep = await lab_proposte.submit(
        outcome, hazard=hazard, today=today, sealed_from=sealed_from, modello=modello
    )
    sid = await sessioni.registra(
        hazard=hazard,
        proponente="modello",
        modello=modello,
        esito=esito,
        modo=outcome.mode,
        tentativi=outcome.attempts,
        errori=outcome.errors,
        prove=len(evidence),
        richieste=len(outcome.requests),
        registrate=rep.registered,
        in_coda=rep.enqueued,
        rifiutate=len(rep.rejected),
        doppioni=len(rep.duplicates),
        oltre_il_tetto=rep.over_budget,
    )
    return {"sessione": sid, "esito": esito, "modello": modello, **_report(rep)}


def _report(rep: Any) -> dict[str, Any]:
    return {
        "registrate": rep.registered,
        "in_coda": rep.enqueued,
        "rifiutate": [{"ipotesi": h, "motivi": m} for h, m in rep.rejected],
        "doppioni": rep.duplicates,
        "oltre_il_tetto": rep.over_budget,
    }


async def run(args: Any) -> int:
    from limen.data.db import close_pool, init_pool
    from limen.data.repos import lab_pianificazioni_repo as sessioni

    await init_pool()
    try:
        if args.confronto:
            da = None if args.giorni is None else datetime.now(UTC) - timedelta(days=args.giorni)
            out: Any = await sessioni.confronto(da)
        else:
            out = await session(args.pericolo, baseline=args.baseline)
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n")
        return 0
    finally:
        await close_pool()


def add_parser(lab_actions: Any) -> None:
    pr = lab_actions.add_parser(
        "pianifica",
        help="il planner propone misure (o la baseline senza AI); --confronto fra i due (#870)",
    )
    pr.add_argument("--pericolo", choices=("landslide", "flood", "wildfire"), default="landslide")
    pr.add_argument("--baseline", action="store_true", help="la baseline senza AI, non il modello")
    pr.add_argument("--confronto", action="store_true", help="il confronto, senza proporre")
    pr.add_argument("--giorni", type=int, default=None, help="solo gli ultimi N giorni")


__all__ = ["add_parser", "run", "session"]
