"""Persistence + dedup for :class:`forecast_dispatches` (predictive alerts)."""

from __future__ import annotations

import json
from datetime import date, timedelta

from limen.core.logging import get_logger
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.db import acquire

log = get_logger(__name__)


async def dispatched_within(
    aoi_id: str,
    *,
    horizon_h: int,
    window: timedelta,
    hazard: HazardType = DEFAULT_HAZARD,
) -> bool:
    """``True`` when a forecast alert for (aoi, hazard, horizon) fired inside
    the window."""
    if window.total_seconds() <= 0:
        return False
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT 1 FROM forecast_dispatches
            WHERE aoi_id = $1 AND horizon_h = $2 AND hazard_type = $4
              AND istat_code IS NULL
              AND dispatched_at >= now() - $3::interval
            LIMIT 1
            """,
            aoi_id,
            horizon_h,
            window,
            hazard.value,
        )
    return row is not None


async def record_dispatch(
    *,
    aoi_id: str,
    horizon_h: int,
    max_level: str,
    max_score: float,
    cells_alerted: int,
    channels: dict[str, bool],
    summary: str | None,
    hazard: HazardType = DEFAULT_HAZARD,
) -> None:
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO forecast_dispatches (
                aoi_id, hazard_type, horizon_h, max_level, max_score,
                cells_alerted, channels, summary
            ) VALUES ($1, $2, $3, $4, $5, $6, $7::jsonb, $8)
            """,
            aoi_id,
            hazard.value,
            horizon_h,
            max_level,
            max_score,
            cells_alerted,
            json.dumps(channels, default=str),
            summary,
        )
    log.info(
        "forecast_dispatches.recorded",
        aoi_id=aoi_id,
        horizon_h=horizon_h,
        cells=cells_alerted,
    )


async def comune_max_sent(
    pairs: list[tuple[str, date]],
    *,
    horizon_h: int,
    window: timedelta,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[tuple[str, date], float]:
    """Il valore più alto spedito dentro ``window`` per (comune, giorno di destinazione, orizzonte).

    La dedup della previsione per comune (#884): un comune-giorno si spedisce
    una volta per orizzonte, e di nuovo solo se la classe sale. Fuori dalla
    finestra (``FORECAST__DEDUP_WINDOW_HOURS``) la spedizione non conta più;
    una finestra nulla non sopprime niente, come per regione.
    """
    if not pairs or window.total_seconds() <= 0:
        return {}
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT fd.istat_code, fd.target_day, max(fd.max_score) AS s
            FROM forecast_dispatches fd
            JOIN unnest($1::text[], $2::date[]) AS k(istat, d)
              ON fd.istat_code = k.istat AND fd.target_day = k.d
            WHERE fd.hazard_type = $3 AND fd.horizon_h = $4
              AND fd.dispatched_at >= now() - $5::interval
            GROUP BY fd.istat_code, fd.target_day
            """,
            [p[0] for p in pairs],
            [p[1] for p in pairs],
            hazard.value,
            horizon_h,
            window,
        )
    return {(str(r["istat_code"]), r["target_day"]): float(r["s"]) for r in rows}


async def record_comune_dispatches(
    rows: list[tuple[str, str, date, str, float]],
    *,
    horizon_h: int,
    channels: dict[str, bool],
    summary: str | None,
    hazard: HazardType = DEFAULT_HAZARD,
) -> None:
    """Una riga per comune spedito: `(istat, aoi, giorno, livello, valore)`."""
    async with acquire() as conn, conn.transaction():
        for istat, aoi_id, giorno, level, value in rows:
            await conn.execute(
                """
                INSERT INTO forecast_dispatches (
                    aoi_id, hazard_type, horizon_h, max_level, max_score,
                    cells_alerted, channels, summary, istat_code, target_day
                ) VALUES ($1, $2, $3, $4, $5, 0, $6::jsonb, $7, $8, $9)
                """,
                aoi_id,
                hazard.value,
                horizon_h,
                level,
                value,
                json.dumps(channels, default=str),
                summary,
                istat,
                giorno,
            )
