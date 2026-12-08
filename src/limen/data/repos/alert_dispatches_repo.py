"""Persistence + dedup queries for :class:`alert_dispatches`."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from limen.core.logging import get_logger
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.db import acquire

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class AlertDispatchRow:
    """One persisted dispatch outcome."""

    cell_id: str | None
    aoi_id: str
    level: str
    score: float
    priority: float
    channels: dict[str, bool]
    summary: str | None
    dispatched_at: datetime | None = None
    hazard_type: HazardType = DEFAULT_HAZARD
    #: Valorizzato solo dall'allerta per comune (`ALERT__LEVEL=comune`), con `cell_id` None.
    istat_code: str | None = None


async def insert_many(rows: Iterable[AlertDispatchRow]) -> int:
    """Insert dispatch outcomes (one row per cell) in a single transaction."""
    rows_list = list(rows)
    if not rows_list:
        return 0
    async with acquire() as conn, conn.transaction():
        for r in rows_list:
            await conn.execute(
                """
                INSERT INTO alert_dispatches (
                    cell_id, aoi_id, hazard_type, level, score, priority,
                    channels, summary, istat_code
                ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9)
                """,
                r.cell_id,
                r.aoi_id,
                r.hazard_type.value,
                r.level,
                r.score,
                r.priority,
                json.dumps(r.channels, default=str),
                r.summary,
                r.istat_code,
            )
    log.info("alert_dispatches.insert_many", count=len(rows_list))
    return len(rows_list)


async def reserve_comune_dispatches(rows: Iterable[AlertDispatchRow]) -> list[int]:
    """Le righe dei comuni, scritte **prima** di spedire; ritorna gli id.

    La dedup per comune-giorno legge queste righe: scritte prima, un errore
    del database dopo l'invio non fa ripartire lo stesso comune a ogni sweep.
    Il prezzo è l'opposto: un invio fallito resta segnato, al più una volta.
    I canali si completano dopo con :func:`set_channels`.
    """
    rows_list = list(rows)
    ids: list[int] = []
    if not rows_list:
        return ids
    async with acquire() as conn, conn.transaction():
        for r in rows_list:
            ids.append(
                await conn.fetchval(
                    """
                    INSERT INTO alert_dispatches (
                        cell_id, aoi_id, hazard_type, level, score, priority,
                        channels, summary, istat_code
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8, $9)
                    RETURNING id
                    """,
                    r.cell_id,
                    r.aoi_id,
                    r.hazard_type.value,
                    r.level,
                    r.score,
                    r.priority,
                    json.dumps(r.channels, default=str),
                    r.summary,
                    r.istat_code,
                )
            )
    return ids


async def set_channels(ids: Iterable[int], channels: dict[str, bool]) -> None:
    """Gli esiti per canale sulle righe riservate da :func:`reserve_comune_dispatches`."""
    id_list = list(ids)
    if not id_list:
        return
    async with acquire() as conn:
        await conn.execute(
            "UPDATE alert_dispatches SET channels = $2::jsonb WHERE id = ANY($1::bigint[])",
            id_list,
            json.dumps(channels, default=str),
        )


async def delete_dispatches(ids: Iterable[int]) -> None:
    """Toglie le righe riservate di un invio fallito su tutti i canali."""
    id_list = list(ids)
    if not id_list:
        return
    async with acquire() as conn:
        await conn.execute("DELETE FROM alert_dispatches WHERE id = ANY($1::bigint[])", id_list)


async def cells_dispatched_within(
    cell_ids: Iterable[str],
    *,
    window: timedelta,
    now: datetime | None = None,
    hazard: HazardType = DEFAULT_HAZARD,
) -> set[str]:
    """Return the subset of ``cell_ids`` already alerted inside the window.

    Scoped to one hazard: a landslide alert must not suppress a flood alert
    on the same cell. ``now`` is exposed for tests that want a deterministic
    clock.
    """
    cells = list(cell_ids)
    if not cells:
        return set()
    if window.total_seconds() <= 0:
        return set()

    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT DISTINCT cell_id
            FROM alert_dispatches
            WHERE cell_id = ANY($1::text[])
              AND hazard_type = $4
              AND dispatched_at >= COALESCE($2, now()) - $3::interval
            """,
            cells,
            now,
            window,
            hazard.value,
        )
    return {str(r["cell_id"]) for r in rows}


async def comune_day_max_sent(
    istat_codes: Iterable[str],
    *,
    day: date,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[str, float]:
    """Il valore più alto già spedito oggi per comune (giorno italiano), per pericolo.

    È la chiave della dedup per comune-giorno: un comune in allerta si spedisce
    una volta al giorno, e di nuovo solo se la classe del valore sale oltre
    quella di questo.
    """
    codes = list(istat_codes)
    if not codes:
        return {}
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT istat_code, max(score) AS s
            FROM alert_dispatches
            WHERE istat_code = ANY($1::text[])
              AND hazard_type = $2
              AND (dispatched_at AT TIME ZONE 'Europe/Rome')::date = $3
            GROUP BY istat_code
            """,
            codes,
            hazard.value,
            day,
        )
    return {str(r["istat_code"]): float(r["s"]) for r in rows}


async def count_dispatches() -> int:
    async with acquire() as conn:
        row = await conn.fetchrow("SELECT COUNT(*)::bigint AS n FROM alert_dispatches")
    return int(row["n"]) if row else 0


async def fetch_recent(
    *,
    aoi_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Convenience read used by tests and ad-hoc operator queries."""
    if aoi_id is None:
        sql = (
            "SELECT cell_id, aoi_id, level, score, priority, channels, "
            "summary, dispatched_at FROM alert_dispatches "
            "ORDER BY dispatched_at DESC LIMIT $1"
        )
        async with acquire() as conn:
            rows = await conn.fetch(sql, limit)
    else:
        sql = (
            "SELECT cell_id, aoi_id, level, score, priority, channels, "
            "summary, dispatched_at FROM alert_dispatches "
            "WHERE aoi_id = $1 ORDER BY dispatched_at DESC LIMIT $2"
        )
        async with acquire() as conn:
            rows = await conn.fetch(sql, aoi_id, limit)
    out: list[dict[str, Any]] = []
    for r in rows:
        channels = r["channels"]
        if isinstance(channels, str):
            channels = json.loads(channels)
        out.append(
            {
                "cell_id": r["cell_id"],
                "aoi_id": r["aoi_id"],
                "level": r["level"],
                "score": float(r["score"]),
                "priority": float(r["priority"]),
                "channels": channels or {},
                "summary": r["summary"],
                "dispatched_at": r["dispatched_at"],
            }
        )
    return out
