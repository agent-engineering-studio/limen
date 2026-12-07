"""Le sessioni del planner del laboratorio (#870 parte 2, migrazione 114)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from limen.core.lab_planner import Session
from limen.data.db import acquire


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
            json.dumps([e[:500] for e in errors]),
            evidence,
            requests,
            list(registered),
            list(enqueued),
            rejected,
            duplicates,
            over_cap,
        )
    return sid


async def recent_model_sessions(limit: int = 20) -> list[Session]:
    """Le ultime sessioni del modello, di ogni pericolo: il fornitore è uno solo."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT started_at, outcome FROM lab_planner_sessions WHERE proposer = 'model'"
            " ORDER BY started_at DESC LIMIT $1",
            limit,
        )
    return [Session(r["started_at"], r["outcome"]) for r in rows]


async def compare(since: datetime | None = None) -> list[dict[str, Any]]:
    """Per proponente e pericolo: sessioni, richieste, proposte e cosa ne è stato.

    «Utile» (``useful``) è una corsa finita che una persona ha deciso GO:
    Limen non decide da solo che una misura è servita."""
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
                WHERE $1::timestamptz IS NULL OR started_at >= $1
                GROUP BY 1, 2
            ),
            p AS (
                SELECT CASE WHEN pr.modello = 'baseline' THEN 'baseline' ELSE 'model' END
                           AS proposer,
                       pr.hazard_type::text AS hazard,
                       count(*) FILTER (WHERE pr.deciso_da IS DISTINCT FROM 'broker') AS valid,
                       count(*) FILTER (WHERE pr.stato = 'accettata') AS accepted,
                       count(*) FILTER (WHERE pr.stato = 'rifiutata'
                                        AND pr.deciso_da NOT IN ('broker', 'planner'))
                           AS rejected_by_operator,
                       count(e.id) FILTER (WHERE e.stato = 'finito') AS finished,
                       count(e.id) FILTER (WHERE e.decisione = 'GO') AS useful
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
    out = [dict(r) for r in rows]
    for r in out:
        if r["proposer"] == "model":
            r["llm_calls"] = int(spend["calls"])
            r["input_tokens"] = int(spend["inp"])
            r["output_tokens"] = int(spend["outp"])
            r["cost_usd"] = float(spend["usd"])
    return out


__all__ = ["compare", "recent_model_sessions", "record"]
