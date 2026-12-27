"""Le righe che i controlli periodici e il collaudo leggono (#1048). Sola lettura."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

from limen.core.confronto_bollettino import ROMA
from limen.core.forecast_acceptance import HORIZONS, DayState, comune_day
from limen.core.models.hazard import HazardType
from limen.core.quality_checks import DayPair, Signal
from limen.data.db import acquire


async def day_pairs(start: date, end: date) -> list[DayPair]:
    """Per comune e giorno in ``[start, end)``: la previsione a +24 h e il calcolo del giorno.

    «Nessuna allerta» in un giorno finito senza l'ultima lettura non è calma: non misurato."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT hazard_type::text AS hazard, day,
                   bool_or(alert) FILTER (WHERE horizon_h = 24) AS forecast,
                   bool_or(CASE WHEN alert IS FALSE AND NOT measured_now THEN NULL ELSE alert END)
                       FILTER (WHERE horizon_h = 0) AS observed
            FROM comune_alerts
            WHERE horizon_h IN (0, 24) AND day >= $1 AND day < $2
            GROUP BY hazard_type, day, istat_code
            """,
            start,
            end,
        )
    return [DayPair(r["hazard"], r["day"], r["forecast"], r["observed"]) for r in rows]


async def observed_days(hazard: HazardType, start: date, end: date) -> list[Any]:
    async with acquire() as conn:
        return list(
            await conn.fetch(
                "SELECT istat_code, day, CASE WHEN alert IS FALSE AND NOT measured_now THEN NULL "
                "ELSE alert END AS alert FROM comune_alerts WHERE hazard_type = "
                "$1::hazard_type AND horizon_h = 0 AND day >= $2 AND day < $3",
                hazard.value,
                start,
                end,
            )
        )


async def forecast_values(hazard: HazardType, start: date, end: date) -> list[Any]:
    """I valori previsti a +24 h, solo se scritti prima che il giorno cominciasse."""
    async with acquire() as conn:
        return list(
            await conn.fetch(
                """
                SELECT istat_code, day, value, alert IS NOT NULL
                       AND computed_at < day::timestamp AT TIME ZONE 'Europe/Rome' AS measured
                FROM comune_alerts
                WHERE hazard_type = $1::hazard_type AND horizon_h = 24
                  AND day >= $2 AND day < $3
                """,
                hazard.value,
                start,
                end,
            )
        )


async def comuni() -> list[Any]:
    async with acquire() as conn:
        return list(
            await conn.fetch(
                "SELECT c.istat_code, c.name, a.name AS region, ST_X(c.centroid) AS lon, "
                "ST_Y(c.centroid) AS lat FROM comuni c JOIN aoi a ON a.id = c.aoi_id "
                "ORDER BY c.istat_code"
            )
        )


_SIGNALS_SQL = """
SELECT 'rain' AS kind, c.istat_code, c.name, (r.evento_at AT TIME ZONE 'Europe/Rome')::date AS day,
       round(r.mm::numeric, 0) || ' mm in ' || r.finestra_ore || ' h' AS detail
FROM radar_piogge_rare r JOIN comuni c USING (istat_code)
WHERE r.confermato AND r.evento_at >= $1::date
UNION
SELECT 'fire', c.istat_code, c.name, f.fire_date, round(f.area_ha::numeric, 0) || ' ha'
FROM fire_perimeters f JOIN comuni c ON ST_Intersects(c.geom, ST_PointOnSurface(f.geom))
WHERE f.fire_date >= $1
UNION
SELECT 'water', c.istat_code, c.name, (e.event_time AT TIME ZONE 'Europe/Rome')::date,
       'acqua vista dal satellite'
FROM flood_events e JOIN comuni c ON ST_Intersects(c.geom, e.geom)
WHERE e.event_time >= $1::date
"""
_SIGNAL_HAZARDS = {
    "rain": ("flood", "landslide"),
    "fire": ("wildfire",),
    "water": ("flood",),
}


async def signals(since: date) -> tuple[list[Signal], dict[str, date | None]]:
    """I segnali degli strumenti e, per ognuno, l'ultima data nel database."""
    async with acquire() as conn:
        rows = await conn.fetch(_SIGNALS_SQL, since)
        last = await conn.fetchrow(
            "SELECT (SELECT max(evento_at)::date FROM radar_piogge_rare) AS rain, "
            "(SELECT max(fire_date) FROM fire_perimeters) AS fire, "
            "(SELECT max(event_time)::date FROM flood_events) AS water"
        )
    return (
        [
            Signal(
                r["kind"],
                _SIGNAL_HAZARDS[r["kind"]],
                r["istat_code"],
                r["name"],
                r["day"],
                r["detail"] or "",
            )
            for r in rows
        ],
        dict(last),
    )


async def loaded_steps() -> dict[str, date]:
    """Per passo del bootstrap (o archivio nazionale), la regione caricata da più tempo."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT split_part(dataset, ':', 1) AS step, min(at)::date AS loaded
            FROM (SELECT dataset, max(fetched_at) AS at FROM dataset_versions
                  WHERE source = 'static_bootstrap'
                     OR dataset IN ('catasti_incendi', 'fire_perimeters', 'firms_archive')
                  GROUP BY dataset) d
            GROUP BY 1
            """
        )
    return {r["step"]: r["loaded"] for r in rows}


async def day_states(
    hazard: HazardType, start: date, end: date, istat: set[str]
) -> tuple[dict[str, dict[date, DayState]], Counter[str]]:
    """Lo stato di ogni comune-giorno in ``[start, end)``: i conteggi di tutta Italia, e giorno
    per giorno per i comuni ``istat``. Un giorno alla volta: un anno sono milioni di righe."""
    days: dict[str, dict[date, DayState]] = {c: {} for c in istat}
    totals: Counter[str] = Counter()
    day = start
    async with acquire() as conn:
        places = {str(r["istat_code"]) for r in await conn.fetch("SELECT istat_code FROM comuni")}
        while day < end:
            rows: dict[str, dict[int, tuple[bool | None, datetime]]] = {}
            for r in await conn.fetch(
                "SELECT istat_code, horizon_h, alert, computed_at FROM comune_alerts "
                "WHERE hazard_type = $1::hazard_type AND day = $2 AND horizon_h > 0",
                hazard.value,
                day,
            ):
                rows.setdefault(r["istat_code"], {})[r["horizon_h"]] = (
                    r["alert"],
                    r["computed_at"],
                )
            begins = datetime.combine(day, time(), tzinfo=ROMA)
            for c, by_horizon in rows.items():
                mine = [by_horizon.get(h, (None, None)) for h in HORIZONS]
                state = comune_day([a for a, _ in mine], [t for _, t in mine], begins)
                totals[state] += 1
                if c in days:
                    days[c][day] = state
            # Un comune senza nessuna riga (worker fermo) è non misurato, non assente.
            totals["not_measured"] += len(places - rows.keys())
            day += timedelta(days=1)
    return days, totals


#: Il secondo conteggio del collaudo: le stesse regole scritte da capo in SQL.
#: Non deve usare :func:`comune_day`: due strade indipendenti, o non prova niente.
_SECOND_COUNT_SQL = """
WITH ev AS (
    SELECT e ->> 'slug' AS slug, (e ->> 'day')::date AS day,
           jsonb_array_elements_text(e -> 'comuni') AS istat
    FROM jsonb_array_elements($4::jsonb) e
), cd AS (
    SELECT istat_code AS istat, day,
           count(alert) = 3 AS measured,
           COALESCE(bool_or(alert AND computed_at < day::timestamp AT TIME ZONE 'Europe/Rome'),
                    false) AS warned,
           bool_or(computed_at >= day::timestamp AT TIME ZONE 'Europe/Rome') AS late
    FROM comune_alerts
    WHERE hazard_type = $1::hazard_type AND horizon_h IN (24, 48, 72) AND day >= $2 AND day < $3
    GROUP BY istat_code, day
), per_event AS (
    SELECT ev.slug, bool_and(COALESCE(cd.measured, false)) AS measured,
           COALESCE(bool_or(cd.warned), false) AS warned, COALESCE(bool_or(cd.late), false) AS late
    FROM ev LEFT JOIN cd ON cd.istat = ev.istat AND cd.day = ev.day
    GROUP BY ev.slug
)
SELECT (SELECT count(*) FROM per_event) AS events,
       (SELECT count(*) FROM per_event WHERE measured AND warned) AS events_caught,
       (SELECT count(*) FROM per_event WHERE measured AND NOT warned AND late) AS events_late,
       (SELECT count(*) FROM per_event WHERE NOT measured) AS events_not_measured,
       count(*) FILTER (WHERE measured AND warned) AS comune_days_alert,
       count(*) FILTER (WHERE measured AND NOT warned AND NOT late) AS comune_days_calm,
       count(*) FILTER (WHERE measured AND NOT warned AND late) AS comune_days_late,
       count(*) FILTER (WHERE NOT measured)
         + (SELECT count(*)
            FROM comuni c CROSS JOIN generate_series($2::date, $3::date - 1, '1 day') g
            WHERE NOT EXISTS (SELECT 1 FROM cd WHERE cd.istat = c.istat_code AND cd.day = g::date))
         AS comune_days_not_measured
FROM cd
"""


async def second_count(
    hazard: HazardType, start: date, end: date, events: Sequence[tuple[str, date, Sequence[str]]]
) -> dict[str, int]:
    payload = [{"slug": s, "day": d.isoformat(), "comuni": list(c)} for s, d, c in events]
    async with acquire() as conn:
        r = await conn.fetchrow(_SECOND_COUNT_SQL, hazard.value, start, end, json.dumps(payload))
    return {k: int(v) for k, v in dict(r).items()}


async def first_full_day(hazard: HazardType) -> date | None:
    """Il primo giorno previsto a tutti e tre gli orizzonti."""
    async with acquire() as conn:
        day: date | None = await conn.fetchval(
            "SELECT min(day) FROM comune_alerts WHERE hazard_type = $1::hazard_type "
            "AND horizon_h = 72",
            hazard.value,
        )
    return day


async def sources_and_changes(slugs: Sequence[str]) -> dict[str, tuple[Any, datetime]]:
    """Le fonti di ogni evento e l'ultima volta che è cambiato, correzioni comprese."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT v.slug, v.fonti, GREATEST(v.aggiornato_at, (
                SELECT max(c.at) FROM event_corrections c
                WHERE c.hazard_type = v.hazard_type
                  -- Le identità di `event_corrections.verification_reports`.
                  AND (c.event_id = 'stampa:stampa:' || v.slug
                       OR starts_with(c.event_id, 'cronaca:' || v.slug || ':')))) AS changed_at
            FROM verifiche_eventi v WHERE v.slug = ANY($1::text[])
            """,
            list(slugs),
        )
    return {r["slug"]: (json.loads(r["fonti"]), r["changed_at"]) for r in rows}


async def stored_scores(hazard: HazardType, since: datetime, limit: int, seed: int) -> list[Any]:
    """Punteggi salvati, osservati e previsti, scelti con un seme fisso, con i loro fattori."""
    async with acquire() as conn:
        return list(
            await conn.fetch(
                """
                SELECT cell_id, score, factors FROM risk_assessments
                WHERE hazard_type = $1::hazard_type AND computed_at >= $2
                  AND measured IS NOT FALSE
                ORDER BY md5(cell_id || horizon || computed_at::text || $4::text) LIMIT $3
                """,
                hazard.value,
                since,
                limit,
                str(seed),
            )
        )


__all__ = [
    "comuni",
    "day_pairs",
    "day_states",
    "first_full_day",
    "forecast_values",
    "loaded_steps",
    "observed_days",
    "second_count",
    "signals",
    "sources_and_changes",
    "stored_scores",
]
