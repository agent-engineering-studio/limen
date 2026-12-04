"""Forecast-trend persistence — pure selection logic (issue #41)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from limen.agents.workflows.forecast_history import (
    _INSERT_SQL,
    at_or_above,
    cells_to_persist,
    persist_forecast_run,
)
from limen.core.models.context import CellRiskRecord
from limen.core.models.risk import MeteoBreakdown, RiskLevel
from tests.factories import landslide_record


def _cell(cell_id: str, level: RiskLevel, score: float) -> CellRiskRecord:
    return landslide_record(cell_id, score=score, level=level, s=0.1, m=0.1)


def test_at_or_above_ordering() -> None:
    assert at_or_above(RiskLevel.Moderate, RiskLevel.Moderate) is True
    assert at_or_above(RiskLevel.High, RiskLevel.Moderate) is True
    assert at_or_above(RiskLevel.Low, RiskLevel.Moderate) is False
    assert at_or_above(RiskLevel.None_, RiskLevel.Moderate) is False


def test_cells_to_persist_keeps_only_moderate_plus() -> None:
    cells = [
        _cell("a", RiskLevel.None_, 0.1),
        _cell("b", RiskLevel.Low, 0.2),
        _cell("c", RiskLevel.Moderate, 0.4),
        _cell("d", RiskLevel.VeryHigh, 0.9),
    ]
    kept = cells_to_persist(cells)
    assert [c.cell_id for c in kept] == ["c", "d"]


class _Conn:
    def __init__(self) -> None:
        self.inserts: list[tuple[Any, ...]] = []

    @asynccontextmanager
    async def transaction(self) -> Any:
        yield

    async def execute(self, sql: str, *args: Any) -> None:
        if sql == _INSERT_SQL:
            self.inserts.append(args)

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        return []


async def test_a_forecast_without_rain_is_written_as_not_measured() -> None:
    """#345: senza pioggia il Moderato è la sola S, e la riga lo dice."""
    senza_pioggia = MeteoBreakdown(
        caine_excess=0.0,
        caine_norm=0.0,
        api_factor=0.5,
        soil_factor=0.5,
        segnali={"pioggia": False, "api": False, "umidita_suolo": False},
    )
    cells = [
        landslide_record("piove", score=0.5, level=RiskLevel.Moderate, s=0.9, m=0.3),
        landslide_record(
            "secco", score=0.45, level=RiskLevel.Moderate, s=0.9, meteo_terms=senza_pioggia
        ),
    ]
    conn = _Conn()
    assert await persist_forecast_run(conn, 24, cells) == 2
    assert {a[0]: a[-1] for a in conn.inserts} == {"piove": True, "secco": False}
