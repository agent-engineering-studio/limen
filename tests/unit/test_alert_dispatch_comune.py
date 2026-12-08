"""L'allerta pubblica per comune dietro `ALERT__LEVEL` (#884)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

import pytest

from limen.agents.executors import alert_dispatch as ad
from limen.config.settings import AlertSettings
from limen.core.models.context import AggregateAssessment, MonitoringContext
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos.alert_dispatches_repo import AlertDispatchRow
from limen.data.repos.comune_alerts_repo import ComuneAlertRow
from limen.notifications.base import AlertPayload, NotificationChannel
from limen.notifications.comune_payload import build_comune_payload, summary_it
from limen.notifications.dispatcher import NotificationDispatcher
from tests.factories import landslide_record


class _Capture(NotificationChannel):
    name = "capture"
    is_enabled = True

    def __init__(self) -> None:
        self.received: list[AlertPayload] = []

    async def send(self, payload: AlertPayload) -> bool:
        self.received.append(payload)
        return True


def _row(code: str, value: float | None, alert: bool | None) -> ComuneAlertRow:
    return ComuneAlertRow(
        istat_code=code,
        name=f"Comune {code}",
        aoi_id="aoi-x",
        lon=16.8,
        lat=41.1,
        day=date(2026, 12, 8),
        value=value,
        cutoff=0.55,
        alert=alert,
    )


def _ctx() -> MonitoringContext:
    cells = [landslide_record("c1", score=0.8, level=RiskLevel.High, s=0.8, m=0.8)]
    return MonitoringContext(
        aoi_id="aoi-x",
        valuation_time=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
        cell_ids=("c1",),
        cell_results=cells,
        assessment=AggregateAssessment(
            aoi_id="aoi-x",
            model_version="limen-deterministic-v1",
            valuation_time=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
            n_cells=1,
            cells_high_or_above=1,
            cells_by_level={"High": 1},
            top_cells=cells,
        ),
    )


class _Ledger:
    """Il registro di `alert_dispatches`, in memoria."""

    def __init__(self) -> None:
        self.rows: list[AlertDispatchRow] = []

    async def insert(self, rows: Any) -> int:
        batch = list(rows)
        self.rows.extend(batch)
        return len(batch)

    async def comuni(self, codes: Any, *, window: timedelta, **_: Any) -> set[str]:
        asked = set(codes)
        return {r.istat_code for r in self.rows if r.istat_code in asked}

    async def cells(self, codes: Any, *, window: timedelta, **_: Any) -> set[str]:
        asked = set(codes)
        return {r.cell_id for r in self.rows if r.cell_id in asked}


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> _Ledger:
    led = _Ledger()

    async def noop(*_: Any, **__: Any) -> None:
        return None

    async def zero(*_: Any, **__: Any) -> int:
        return 0

    async def no_set(*_: Any, **__: Any) -> set[str]:
        return set()

    async def no_exposure(*_: Any, **__: Any) -> dict[str, float]:
        return {}

    async def no_tags(*_: Any, **__: Any) -> tuple[dict[str, str], dict[str, str]]:
        return {"c1": "072006"}, {"072006": "Bari"}

    async def no_names(*_: Any, **__: Any) -> dict[str, str]:
        return {"c1": "Bari"}

    monkeypatch.setattr(ad, "insert_dispatches", led.insert)
    monkeypatch.setattr(ad, "comuni_dispatched_within", led.comuni)
    monkeypatch.setattr(ad, "cells_dispatched_within", led.cells)
    monkeypatch.setattr(ad, "record_sends", noop)
    monkeypatch.setattr(ad, "insert_aggregates", noop)
    monkeypatch.setattr(ad, "sends_last_hour", zero)
    monkeypatch.setattr(ad, "comuni_alerted_within", no_set)
    monkeypatch.setattr(ad, "comuni_queued", no_set)
    monkeypatch.setattr(ad, "_load_exposure_factors", no_exposure)
    monkeypatch.setattr(ad, "_comune_tags", no_tags)
    monkeypatch.setattr(ad, "_comuni_for_cells", no_names)
    from limen.notifications import telegram_subscribers

    monkeypatch.setattr(telegram_subscribers, "active", lambda _cfg: False)
    return led


def _fetch(rows: list[ComuneAlertRow], monkeypatch: pytest.MonkeyPatch) -> None:
    async def fetch(*_: Any, **__: Any) -> tuple[date, list[ComuneAlertRow]]:
        return date(2026, 12, 8), rows

    monkeypatch.setattr(ad.comune_alerts_repo, "fetch_alerts", fetch)


def _executor(capture: _Capture, level: Literal["cell", "comune"]) -> ad.AlertDispatchExecutor:
    return ad.AlertDispatchExecutor(
        dispatcher=NotificationDispatcher([capture]),
        alert_settings=AlertSettings(
            min_level="High",
            dedup_window_minutes=60,
            level=level,
        ),
    )


async def test_comune_level_dispatches_per_comune_once_in_window(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch([_row("072006", 0.8, True), _row("072007", 0.6, True)], monkeypatch)
    capture = _Capture()
    ex = _executor(capture, "comune")
    first = await ex.run(_ctx())
    assert len(capture.received) == 1
    assert {a.istat_code for a in capture.received[0].aggregates} == {"072006", "072007"}
    assert capture.received[0].cells == []
    assert {r.istat_code for r in ledger.rows} == {"072006", "072007"}
    assert all(r.cell_id is None for r in ledger.rows)
    assert len(first.dispatched_alerts) == 2

    second = await ex.run(_ctx())
    assert len(capture.received) == 1
    assert all(line.startswith("dedup-suppressed comune=") for line in second.dispatched_alerts)

    _fetch(
        [_row("072006", 0.8, True), _row("072008", 0.7, True)],
        monkeypatch,
    )
    await ex.run(_ctx())
    assert len(capture.received) == 2
    assert [a.istat_code for a in capture.received[1].aggregates] == ["072008"]


async def test_none_state_never_dispatched(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch(
        [_row("072006", None, None), _row("072007", 0.2, False), _row("072008", 0.9, None)],
        monkeypatch,
    )
    capture = _Capture()
    result = await _executor(capture, "comune").run(_ctx())
    assert capture.received == []
    assert ledger.rows == []
    assert result.dispatched_alerts == []


async def test_cell_level_unchanged(ledger: _Ledger, monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(*_: Any, **__: Any) -> Any:
        raise AssertionError("il livello cell non legge comune_alerts")

    monkeypatch.setattr(ad.comune_alerts_repo, "fetch_alerts", boom)
    capture = _Capture()
    result = await _executor(capture, "cell").run(_ctx())
    assert len(capture.received) == 1
    p = capture.received[0].model_dump(mode="json", exclude={"dispatched_at"})
    assert p["aoi_id"] == "aoi-x"
    assert p["hazard_type"] == "landslide"
    assert p["max_level"] == "High"
    assert p["max_score"] == 0.8
    assert [c["cell_id"] for c in p["cells"]] == ["c1"]
    assert p["cells"][0]["comune"] == "Bari"
    assert p["cells"][0]["priority"] == 0.8
    assert p["aggregates"] == [
        {
            "istat_code": "072006",
            "comune": "Bari",
            "hazard_type": "landslide",
            "max_level": "High",
            "max_score": 0.8,
            "cells_count": 1,
            "top_cell_ids": ["c1"],
        }
    ]
    assert p["summary_it"] == (
        "Rischio frana, livello alto: 1 area da 1 km² in 1 comune. Bari: 1 area (max 0.80)."
    )
    assert p["pipeline_version"] == "v1-deterministic"
    assert [r.cell_id for r in ledger.rows] == ["c1"]
    assert ledger.rows[0].istat_code is None
    assert len(result.dispatched_alerts) == 1


def test_summary_it_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    import limen.agents.llm_factory as llm

    def no_llm(*_: Any, **__: Any) -> Any:
        raise AssertionError("nessun LLM nel percorso delle allerte")

    for name in dir(llm):
        if name.startswith("resolve") or name.startswith("build"):
            monkeypatch.setattr(llm, name, no_llm)
    rows = [_row("072007", 0.6, True), _row("072006", 0.8, True)]
    a = summary_it(HazardType.LANDSLIDE, "aoi-x", rows)
    assert a == summary_it(HazardType.LANDSLIDE, "aoi-x", list(reversed(rows)))
    assert a == (
        "Limen — allerta rischio frana per AOI aoi-x: 2 comuni oltre la soglia d'allerta. "
        "Comune 072006: valore 0.80 (soglia 0.55); Comune 072007: valore 0.60 (soglia 0.55)."
    )
    payload = build_comune_payload(
        hazard=HazardType.LANDSLIDE,
        aoi_id="aoi-x",
        rows=rows,
        settings=AlertSettings(),
        dispatched_at=datetime(2026, 12, 8, tzinfo=UTC),
        pipeline_version="v1",
    )
    assert payload.summary_it == a
    assert payload.max_level is RiskLevel.VeryHigh


def test_endpoint_returns_rows_and_keeps_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.endpoints import comune_alerts as ep

    seen: dict[str, Any] = {}

    async def fetch(
        hazard: HazardType, horizon_h: int, **kw: Any
    ) -> tuple[date | None, list[ComuneAlertRow]]:
        seen.update(hazard=hazard, horizon_h=horizon_h, **kw)
        return date(2026, 12, 8), [_row("072006", 0.8, True), _row("072007", None, None)]

    monkeypatch.setattr(ep.comune_alerts_repo, "fetch_alerts", fetch)
    app = FastAPI()
    app.include_router(ep.router)
    r = TestClient(app).get("/api/comuni/alerts?hazard=flood&horizon=48")
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["hazard"] is HazardType.FLOOD and seen["horizon_h"] == 48
    assert body["day"] == "2026-12-08"
    assert [i["alert"] for i in body["items"]] == [True, None]
    assert body["items"][1]["value"] is None
