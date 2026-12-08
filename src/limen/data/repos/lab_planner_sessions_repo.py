"""Le sessioni del planner del laboratorio (#870 parte 2, migrazione 114)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from limen.core.lab_planner import Session
from limen.data.db import acquire


def public_error(error: str) -> str:
    """Un errore come si può conservare: il tetto in dollari non esce mai (#870)."""
    start = error.find("Budget")
    if start >= 0 and ("BudgetSuperato" in error or "BudgetExceeded" in error):
        end = error.find(":", start)
        head = error if end < 0 else error[:end]
        return head + ": tetto mensile del budget LLM raggiunto"
    return error[:500]


async def record(
    *,
    hazard: str,
    proposer: str,
    model: str | None,
    outcome: str,
    mode: str | None = None,
    attempts: int = 0,
    errors: Sequence[str] = (),
    evidence: int = 0,
    requests: int = 0,
    registered: Sequence[int] = (),
    enqueued: Sequence[int] = (),
    rejected: int = 0,
    duplicates: int = 0,
    over_cap: int = 0,
) -> int:
    async with acquire() as conn:
        sid: int = await conn.fetchval(
            """
            INSERT INTO lab_planner_sessions
                (hazard_type, proposer, model, outcome, mode, attempts, errors, evidence,
                 requests, registered, enqueued, rejected, duplicates, over_cap)
            VALUES ($1::hazard_type, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10, $11, $12,
                    $13, $14)
            RETURNING id
            """,
            hazard,
            proposer,
            model,
            outcome,
            mode,
            attempts,
            json.dumps([public_error(e) for e in errors]),
            evidence,
            requests,
            list(registered),
            list(enqueued),
            rejected,
            duplicates,
            over_cap,
        )
    return sid


async def recent_model_sessions(limit: int) -> list[Session]:
    """Le ultime ``limit`` sessioni del modello che lo hanno chiamato, di ogni pericolo
    (il fornitore è uno solo); le saltate non contano."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT recorded_at, outcome FROM lab_planner_sessions WHERE proposer = 'model'"
            " AND outcome <> 'skipped' ORDER BY recorded_at DESC LIMIT $1",
            limit,
        )
    return [Session(r["recorded_at"], r["outcome"]) for r in rows]


async def compare(since: datetime | None = None) -> dict[str, Any]:
    """Per proponente e pericolo: sessioni, richieste, proposte e cosa ne è stato;
    a parte, la spesa del ruolo ``Planner``.

    «Utile» (``useful``) è una corsa finita decisa GO, da una persona o dal
    decisore AI dentro il gate. I rifiuti del decisore AI (``rejected_by_ai``)
    si contano a parte da quelli di una persona: il decisore non vede chi ha
    proposto, così il confronto fra modello e baseline resta cieco. La spesa è una sola,
    per tutti i pericoli, e comprende le prove di `limen llm-check`."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            WITH s AS (
                SELECT proposer, hazard_type::text AS hazard,
                       count(*) AS sessions,
                       count(*) FILTER (WHERE outcome = 'call_error') AS call_errors,
                       count(*) FILTER (WHERE outcome = 'fallback') AS off_contract,
                       count(*) FILTER (WHERE outcome = 'skipped') AS skipped,
                       coalesce(sum(requests), 0) AS requests,
                       coalesce(sum(rejected), 0) AS rejected_by_broker,
                       coalesce(sum(duplicates), 0) AS duplicates
                FROM lab_planner_sessions
                WHERE $1::timestamptz IS NULL OR recorded_at >= $1
                GROUP BY 1, 2
            ),
            p AS (
                SELECT CASE WHEN pr.modello = 'baseline' THEN 'baseline' ELSE 'model' END
                           AS proposer,
                       pr.hazard_type::text AS hazard,
                       count(*) FILTER (WHERE pr.deciso_da IS DISTINCT FROM 'broker') AS valid,
                       count(*) FILTER (WHERE pr.stato = 'accettata') AS accepted,
                       count(*) FILTER (WHERE pr.stato = 'rifiutata'
                                        AND pr.deciso_da LIKE 'operatore%')
                           AS rejected_by_operator,
                       count(*) FILTER (WHERE pr.stato = 'rifiutata'
                                        AND pr.deciso_da LIKE 'ai-decider:%')
                           AS rejected_by_ai,
                       count(e.id) FILTER (WHERE e.stato = 'finito') AS finished,
                       count(e.id) FILTER (WHERE e.stato = 'finito' AND e.decisione = 'GO')
                           AS useful
                FROM lab_proposte pr
                LEFT JOIN esperimenti e ON e.id = pr.esperimento_id
                WHERE $1::timestamptz IS NULL OR pr.creata_at >= $1
                GROUP BY 1, 2
            )
            SELECT coalesce(s.proposer, p.proposer) AS proposer,
                   coalesce(s.hazard, p.hazard) AS hazard,
                   coalesce(s.sessions, 0) AS sessions,
                   coalesce(s.call_errors, 0) AS call_errors,
                   coalesce(s.off_contract, 0) AS off_contract,
                   coalesce(s.skipped, 0) AS skipped,
                   coalesce(s.requests, 0) AS requests,
                   coalesce(s.rejected_by_broker, 0) AS rejected_by_broker,
                   coalesce(s.duplicates, 0) AS duplicates,
                   coalesce(p.valid, 0) AS valid,
                   coalesce(p.accepted, 0) AS accepted,
                   coalesce(p.rejected_by_operator, 0) AS rejected_by_operator,
                   coalesce(p.rejected_by_ai, 0) AS rejected_by_ai,
                   coalesce(p.finished, 0) AS finished,
                   coalesce(p.useful, 0) AS useful
            FROM s FULL JOIN p ON s.proposer = p.proposer AND s.hazard = p.hazard
            ORDER BY 2, 1
            """,
            since,
        )
        spend = await conn.fetchrow(
            "SELECT coalesce(sum(costo_usd), 0) AS usd, coalesce(sum(input_tokens), 0) AS inp,"
            " coalesce(sum(output_tokens), 0) AS outp, count(*) AS calls FROM spesa_llm"
            " WHERE origine = 'Planner' AND ($1::timestamptz IS NULL OR registrata_at >= $1)",
            since,
        )
    return {
        "by_proposer": [dict(r) for r in rows],
        "planner_spend": {
            "llm_calls": int(spend["calls"]),
            "input_tokens": int(spend["inp"]),
            "output_tokens": int(spend["outp"]),
            "cost_usd": float(spend["usd"]),
        },
    }


_SESSION_COLUMNS = (
    "id, hazard_type::text AS hazard, proposer, model, outcome, mode, errors,"
    " requests, cardinality(registered) AS registered,"
    " cardinality(enqueued) AS enqueued, rejected, duplicates, over_cap, recorded_at"
)


def _sessions(rows: Sequence[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        e = d["errors"]
        d["errors"] = json.loads(e) if isinstance(e, str) else list(e or [])
        out.append(d)
    return out


async def since(start: datetime) -> list[dict[str, Any]]:
    """Le sessioni registrate da ``start``, dalla più recente: esito e conti (#879).

    Gli errori sono già pubblici (:func:`public_error`): il tetto in dollari
    non c'è."""
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_SESSION_COLUMNS} FROM lab_planner_sessions WHERE recorded_at >= $1"
            " ORDER BY recorded_at DESC",
            start,
        )
    return _sessions(rows)


async def recent(limit: int) -> list[dict[str, Any]]:
    """Le ultime ``limit`` sessioni, di ogni proponente, dalla più recente."""
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_SESSION_COLUMNS} FROM lab_planner_sessions"
            " ORDER BY recorded_at DESC, id DESC LIMIT $1",
            limit,
        )
    return _sessions(rows)


__all__ = ["compare", "public_error", "recent", "recent_model_sessions", "record", "since"]
