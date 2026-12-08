"""L'allerta per comune, calcolata da limen-core e scritta in ``comune_alerts`` (#884).

Dal punteggio per cella al valore del comune (massimo sulle sole celle
misurate), poi alla regola in vigore (`active_rule`) e all'upsert. Chi legge
(il laboratorio, le tile) trova una riga per (comune, pericolo, giorno,
orizzonte).

* ``horizon_h = 0``: le righe del giorno di ``risk_assessments`` (la storia è
  rada, scrive solo chi cambia o batte il cuore) più lo stato corrente di
  ``latest_risk`` se è del giorno.
* ``horizon_h > 0``: ``latest_forecast`` tiene da Moderato in su più le celle
  non misurate, quindi una cella assente è misurata e sotto Moderato: vale 0.
  Ma solo se la corsa di quel pericolo è finita bene (`job_runs`, una riga per
  pericolo): senza, non si sa e il valore è ``None``.

Un comune senza celle misurate ha valore e allerta ``None``, mai ``False``.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from limen.core.active_rule import active_rule
from limen.core.comune_alerts import comune_alert_states, comune_day_values
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import acquire

log = get_logger(__name__)

ROME = ZoneInfo("Europe/Rome")
FORECAST_JOB_ID = "limen-forecast-history"
#: Le corse previsionali sono ogni 6 ore (02/08/14/20): una corsa finita da
#: più di 8 ore non è «la corsa di adesso».
FORECAST_RUN_MAX_AGE = timedelta(hours=8)

_OBSERVED_SQL = """
SELECT istat_code, h, max(v) AS v
FROM (
    SELECT cc.istat_code,
           date_trunc('hour', ra.computed_at) AS h,
           max(ra.score) FILTER (WHERE ra.measured IS NOT FALSE) AS v
    FROM risk_assessments ra
    JOIN cell_comune_tutte cc ON cc.cell_id = ra.cell_id
    WHERE ra.hazard_type = $1::hazard_type
      AND ra.horizon NOT LIKE '+%'
      AND ra.computed_at >= $2 AND ra.computed_at < $3
    GROUP BY 1, 2
    UNION ALL
    SELECT cc.istat_code,
           date_trunc('hour', lr.computed_at) AS h,
           max(lr.score) FILTER (WHERE lr.measured IS NOT FALSE) AS v
    FROM latest_risk lr
    JOIN cell_comune_tutte cc ON cc.cell_id = lr.cell_id
    WHERE lr.hazard_type = $1::hazard_type
      AND lr.score IS NOT NULL
      AND lr.computed_at >= $2 AND lr.computed_at < $3
    GROUP BY 1, 2
) t
GROUP BY istat_code, h
"""

# Il LEFT JOIN porta tutte le celle del comune: la cella senza riga di
# previsione per il giorno vale 0 (misurata, sotto Moderato), quella con
# `measured = false` non entra nel massimo.
_FORECAST_SQL = """
SELECT cc.istat_code,
       max(CASE WHEN lf.cell_id IS NULL THEN 0.0
                WHEN lf.measured IS NOT FALSE THEN lf.score END) AS v
FROM cell_comune_tutte cc
LEFT JOIN latest_forecast lf
       ON lf.cell_id = cc.cell_id
      AND lf.hazard_type = $1::hazard_type
      AND lf.horizon_h = $2
      AND lf.target_at >= $3 AND lf.target_at < $4
GROUP BY cc.istat_code
"""

_FORECAST_RUN_SQL = """
SELECT EXISTS (
    SELECT 1 FROM job_runs
    WHERE job_id = $1 AND scope = $2 AND status = 'ok' AND started_at >= $3
)
"""

_HISTORY_SQL = """
SELECT istat_code, day, value
FROM comune_alerts
WHERE hazard_type = $1::hazard_type AND horizon_h = 0 AND day >= $2 AND day < $3
"""

_UPSERT_SQL = """
INSERT INTO comune_alerts
    (istat_code, hazard_type, day, horizon_h, value, cutoff, alert,
     params_version_id, computed_at)
SELECT r.istat_code, $1::hazard_type, $2::date, $3::int, r.value, $4::float8, r.alert,
       $5::bigint, $6::timestamptz
FROM unnest($7::text[], $8::float8[], $9::boolean[]) AS r(istat_code, value, alert)
ON CONFLICT (istat_code, hazard_type, day, horizon_h) DO UPDATE SET
    value = EXCLUDED.value,
    cutoff = EXCLUDED.cutoff,
    alert = EXCLUDED.alert,
    params_version_id = EXCLUDED.params_version_id,
    computed_at = EXCLUDED.computed_at
"""


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Gli istanti, in UTC, di inizio e fine del giorno italiano."""
    start = datetime.combine(day, time.min, tzinfo=ROME)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=ROME)
    return start, end


async def _observed(
    conn: Any, hazard: HazardType, start: datetime, end: datetime
) -> dict[str, dict[datetime, float | None]]:
    hourly: dict[str, dict[datetime, float | None]] = defaultdict(dict)
    for r in await conn.fetch(_OBSERVED_SQL, hazard.value, start, end):
        hourly[r["istat_code"]][r["h"]] = r["v"]
    return hourly


async def _forecast(
    conn: Any, hazard: HazardType, horizon_h: int, start: datetime, end: datetime, now: datetime
) -> dict[str, dict[datetime, float | None]]:
    done = await conn.fetchval(
        _FORECAST_RUN_SQL, FORECAST_JOB_ID, hazard.value, now - FORECAST_RUN_MAX_AGE
    )
    if not done:
        log.info("comune_alerts.no_forecast_run", hazard=hazard.value, horizon_h=horizon_h)
        return {}
    return {
        r["istat_code"]: {start: r["v"]}
        for r in await conn.fetch(_FORECAST_SQL, hazard.value, horizon_h, start, end)
    }


async def compute_and_store(hazard: HazardType, day: date, horizon_h: int, now: datetime) -> int:
    """Calcola l'allerta dei comuni per ``day`` e la scrive. Torna le righe scritte.

    ``horizon_h`` 0 è l'osservato (il giorno in corso mentre si compone),
    24/48/72 la previsione. Un orizzonte senza corsa previsionale finita
    non scrive niente: meglio nessuna riga che un 0 inventato.
    """
    params, version_id = await active_rule(hazard)
    start, end = day_bounds(day)
    async with acquire() as conn:
        if horizon_h == 0:
            hourly = await _observed(conn, hazard, start, end)
        else:
            hourly = await _forecast(conn, hazard, horizon_h, start, end, now)
        if not hourly:
            return 0
        today = comune_day_values(hourly, ROME)
        history_start = day - timedelta(days=params.window_days)
        series: dict[str, dict[date, float | None]] = defaultdict(dict)
        for r in await conn.fetch(_HISTORY_SQL, hazard.value, history_start, day):
            series[r["istat_code"]][r["day"]] = r["value"]
        for comune, per_day in today.items():
            series[comune].update(per_day)
        states = comune_alert_states(series, params, day)
        codes = list(today)
        await conn.execute(
            _UPSERT_SQL,
            hazard.value,
            day,
            horizon_h,
            params.cutoff,
            version_id,
            now,
            codes,
            [today[c].get(day) for c in codes],
            [states.get(c) for c in codes],
        )
    return len(codes)


async def compute_and_store_safe(
    hazard: HazardType, day: date, horizon_h: int, now: datetime
) -> int:
    """Come `compute_and_store`, ma un errore si registra e basta.

    L'allerta per comune viene dopo lo sweep e dopo la previsione: se fallisce
    non deve fermare né l'uno né l'altra.
    """
    try:
        return await compute_and_store(hazard, day, horizon_h, now)
    except Exception as exc:
        log.error(
            "comune_alerts.failed",
            hazard=hazard.value,
            horizon_h=horizon_h,
            error=str(exc),
            error_type=type(exc).__name__,
        )
        return 0
