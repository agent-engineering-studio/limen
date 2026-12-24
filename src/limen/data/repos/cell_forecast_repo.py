"""La previsione corrente di una cella a +24/+48/+72 h, per la scheda (#843).

Dallo stato previsionale corrente (`latest_forecast`, migrazioni 057 e 106),
che per cella e orizzonte tiene le celle da Moderato in su **e** ogni cella
non misurata. Una scadenza senza riga vuol dire due cose diverse, e la scheda
deve dire quale:

* ``below``: la corsa del pericolo è riuscita (lo dice il registro dello
  scheduler, `job_runs`) e la cella non ha riga — prevista sotto Moderato.
  Senza numero: la tabella non lo tiene, e inventarlo sarebbe peggio;
* ``unknown``: nessuna corsa riuscita copre quella scadenza — non lo so,
  mai «calma».

Una riga con ``measured`` falso è ``unmeasured``: il suo punteggio è la sola
predisposizione e non si mostra, come per l'adesso.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from limen.data.db import acquire
from limen.data.repos.forecast_schedule import stato_corse_per_pericolo

_ROWS_SQL = """
SELECT horizon_h, score, class, measured, run_at, target_at
FROM latest_forecast
WHERE cell_id = $1 AND hazard_type = $2::hazard_type AND target_at > $3
"""

#: Come il registro per pericolo di `forecast_schedule`, ristretto a uno.
_RUNS_SQL = """
SELECT scope AS hazard, status, started_at, finished_at,
       (metrics->>'total')::int AS cells
FROM job_runs
WHERE job_id = $1
  AND scope = $2::text
  AND status IN ('ok', 'error')
  AND started_at >= $3::timestamptz - interval '3 days'
ORDER BY started_at DESC
"""


def compose_horizons(
    rows: list[dict[str, Any]],
    last_ok_at: datetime | None,
    horizons: tuple[int, ...],
    now: datetime,
) -> list[dict[str, Any]]:
    """Pure: una voce per orizzonte, con lo stato che la scheda deve dire."""
    by_h = {int(r["horizon_h"]): r for r in rows}
    out: list[dict[str, Any]] = []
    for h in horizons:
        r = by_h.get(h)
        if r is not None:
            measured = r["measured"] is not False
            out.append(
                {
                    "horizon_h": h,
                    "state": "forecast" if measured else "unmeasured",
                    "measured": measured,
                    "score": round(float(r["score"]), 3) if measured else None,
                    "level": str(r["class"]) if measured else None,
                    "run_at": r["run_at"].isoformat(),
                    "valid_at": r["target_at"].isoformat(),
                }
            )
            continue
        valid = None if last_ok_at is None else last_ok_at + timedelta(hours=h)
        if valid is not None and valid > now:
            out.append(
                {
                    "horizon_h": h,
                    "state": "below",
                    "measured": True,
                    "score": None,
                    "level": None,
                    "run_at": last_ok_at.isoformat() if last_ok_at else None,
                    "valid_at": valid.isoformat(),
                }
            )
        else:
            out.append(
                {
                    "horizon_h": h,
                    "state": "unknown",
                    "measured": None,
                    "score": None,
                    "level": None,
                    "run_at": None,
                    "valid_at": None,
                }
            )
    return out


async def cell_horizons(*, cell_id: str, hazard: str, now: datetime) -> dict[str, Any]:
    """La previsione corrente della cella per orizzonte, con l'ultima corsa."""
    from limen.agents.workflows.forecast_history import FORECAST_HORIZONS
    from limen.api.jobs.ids import JOB_FORECAST_HISTORY

    async with acquire() as conn:
        rows = await conn.fetch(_ROWS_SQL, cell_id, hazard, now)
        runs = await conn.fetch(_RUNS_SQL, JOB_FORECAST_HISTORY, hazard, now)
    run = stato_corse_per_pericolo([dict(r) for r in runs]).get(hazard)
    last_ok: str | None = None if run is None else run["last_ok_at"]
    last_ok_at = None if last_ok is None else datetime.fromisoformat(last_ok)
    return {
        "cell_id": cell_id,
        "hazard": hazard,
        "stored_from": "Moderate",
        "run": None
        if run is None
        else {"state": run["state"], "started_at": run["started_at"], "last_ok_at": last_ok},
        "steps": compose_horizons(
            [dict(r) for r in rows], last_ok_at, tuple(FORECAST_HORIZONS), now
        ),
    }
