"""Il lotto meteo (#854) contro un PostgreSQL vero: le righe di `job_runs`.

I test unitari sostituiscono il repo; qui si prova che le righe passano il
CHECK di `status` (046) e che le metriche arrivano in `metrics` come JSON,
compreso il `warn` che diventa `ok` con l'avviso.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from limen.api.jobs.weather_batch import WeatherTask, run_batch, summarize
from limen.data.db import acquire

pytestmark = pytest.mark.integration


async def test_each_task_leaves_its_row(pg_pool: object) -> None:
    async with acquire() as conn:
        await conn.execute("DELETE FROM job_runs WHERE scope LIKE 'weather.%'")

    async def archive() -> dict[str, Any]:
        raise OSError("disco pieno")

    async def canary() -> dict[str, Any]:
        return {"probes": 7, "failing": ["rain-models"], "status": "warn"}

    async def prune() -> dict[str, Any]:
        await asyncio.sleep(5)
        return {}

    out = await run_batch(
        [
            WeatherTask("archive", archive, 60),
            WeatherTask("canary", canary, 60),
            WeatherTask("prune", prune, 0.05),
        ],
        budget_s=600,
    )
    assert summarize(out)["failed"] == ["archive", "prune"]

    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT job_id, scope, status, metrics, finished_at FROM job_runs "
            "WHERE scope LIKE 'weather.%' ORDER BY id"
        )
    assert [(r["scope"], r["status"]) for r in rows] == [
        ("weather.archive", "error"),
        ("weather.canary", "ok"),
        ("weather.prune", "error"),
    ]
    assert {r["job_id"] for r in rows} == {"limen-nightly"}
    assert all(r["finished_at"] is not None for r in rows)
    metrics = [
        json.loads(r["metrics"]) if isinstance(r["metrics"], str) else r["metrics"] for r in rows
    ]
    assert metrics[0]["error_type"] == "OSError"
    assert metrics[1]["avviso"] is True
    assert metrics[1]["failing"] == ["rain-models"]
    assert metrics[2]["reason"] == "timed out after 0.05s"
    assert all("timeout_s" in m and "budget_remaining_s" in m for m in metrics)
