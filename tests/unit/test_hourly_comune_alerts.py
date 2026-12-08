"""L'ultimo sweep prima di mezzanotte non perde il suo giorno (#884)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from limen.api.jobs import hourly_monitoring as hm
from limen.core.models.hazard import HazardType
from limen.data.repos import comune_alerts_repo


async def _giorni(
    monkeypatch: pytest.MonkeyPatch, inizio: datetime, adesso: datetime
) -> list[date]:
    visti: list[date] = []

    async def fake(hazard: HazardType, day: date, horizon_h: int, now: datetime) -> int:
        assert horizon_h == 0
        visti.append(day)
        return 0

    monkeypatch.setattr(comune_alerts_repo, "compute_and_store_safe", fake)
    await hm._comune_alerts(HazardType.LANDSLIDE, inizio, adesso)
    return visti


async def test_sweep_across_rome_midnight_computes_both_days(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 22:50 UTC = 23:50 a Roma il 1/12; finisce alle 23:10 UTC = 00:10 il 2/12.
    giorni = await _giorni(
        monkeypatch,
        datetime(2026, 12, 1, 22, 50, tzinfo=UTC),
        datetime(2026, 12, 1, 23, 10, tzinfo=UTC),
    )
    assert giorni == [date(2026, 12, 1), date(2026, 12, 2)]


async def test_sweep_within_one_day_computes_it_once(monkeypatch: pytest.MonkeyPatch) -> None:
    giorni = await _giorni(
        monkeypatch,
        datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        datetime(2026, 12, 1, 10, 20, tzinfo=UTC),
    )
    assert giorni == [date(2026, 12, 1)]
