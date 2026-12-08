"""Le righe per comune di `forecast_dispatches` (124) non entrano nei lettori per AOI (#884)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any

import pytest

from limen.core.models.hazard import HazardType


class _Conn:
    def __init__(self) -> None:
        self.sql: list[str] = []

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        self.sql.append(sql)
        return None

    async def fetch(self, sql: str, *args: Any) -> Any:
        self.sql.append(sql)
        return []


def _use(monkeypatch: pytest.MonkeyPatch, module: Any) -> _Conn:
    conn = _Conn()

    @asynccontextmanager
    async def _acquire():
        yield conn

    monkeypatch.setattr(module, "acquire", _acquire)
    return conn


async def test_aoi_dedup_ignores_comune_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import forecast_dispatches_repo as repo

    conn = _use(monkeypatch, repo)
    assert not await repo.dispatched_within(
        "it-puglia", horizon_h=24, window=timedelta(hours=6), hazard=HazardType.LANDSLIDE
    )
    assert "istat_code IS NULL" in conn.sql[0]


async def test_forecast_endpoint_lists_only_aoi_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.api.endpoints import alerts

    conn = _use(monkeypatch, alerts)
    body = await alerts.list_forecast_alerts(object(), since_hours=72, limit=50, hazard=None)  # type: ignore[arg-type]
    assert body == {"items": []}
    assert "istat_code IS NULL" in conn.sql[0]
