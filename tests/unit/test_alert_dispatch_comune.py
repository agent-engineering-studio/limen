"""L'allerta pubblica per comune dietro `ALERT__LEVEL` (#884)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Literal

import pytest

from limen.agents.executors import alert_dispatch as ad
from limen.agents.executors.risk_scoring import RiskScoringExecutor, alertable
from limen.agents.workflows.forecast import ForecastRun
from limen.api.jobs import forecast_monitoring as fm
from limen.api.jobs import hourly_monitoring as hm
from limen.config.settings import AlertSettings, Settings, get_settings
from limen.core.models.context import AggregateAssessment, CellRiskRecord, MonitoringContext
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    FloodBreakdown,
    HazardBreakdown,
    RiskLevel,
    RiskScore,
    StaticFactors,
)
from limen.data.repos import comune_alerts_repo
from limen.data.repos.alert_dispatches_repo import AlertDispatchRow
from limen.data.repos.comune_alerts_repo import ComuneAlertRow
from limen.notifications import comune_dispatch as cd
from limen.notifications.base import AlertPayload, NotificationChannel
from limen.notifications.comune_payload import build_comune_payload, summary_it
from limen.notifications.dispatcher import NotificationDispatcher
from tests.factories import NEUTRAL_METEO, landslide_record

# Il payload per cella com'era prima di #884, congelato: `level=cell` non lo cambia.
GOLDEN_CELL_PAYLOAD: dict[str, Any] = {
    "aoi_id": "aoi-x",
    "hazard_type": "landslide",
    "max_level": "High",
    "max_score": 0.8,
    "cells": [
        {
            "cell_id": "c1",
            "score": 0.8,
            "level": "High",
            "priority": 0.8,
            "map_url": "http://localhost:5173/?aoi=aoi-x&cell=c1",
            "comune": "Bari",
        }
    ],
    "aggregates": [
        {
            "istat_code": "072006",
            "comune": "Bari",
            "hazard_type": "landslide",
            "max_level": "High",
            "max_score": 0.8,
            "cells_count": 1,
            "top_cell_ids": ["c1"],
        }
    ],
    "summary_it": (
        "Rischio frana, livello alto: 1 area da 1 km² in 1 comune. Bari: 1 area (max 0.80)."
    ),
    "cascade": [],
    "map_url": "http://localhost:5173/?aoi=aoi-x",
    "pipeline_version": "v1-deterministic",
}


class _Capture(NotificationChannel):
    name = "capture"
    is_enabled = True

    def __init__(self) -> None:
        self.received: list[AlertPayload] = []

    async def send(self, payload: AlertPayload) -> bool:
        self.received.append(payload)
        return True


def _row(code: str, value: float | None, alert: bool | None, aoi: str = "aoi-x") -> ComuneAlertRow:
    return ComuneAlertRow(
        istat_code=code,
        name=f"Comune {code}",
        aoi_id=aoi,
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
    """`alert_dispatches` e `alert_aggregates`, in memoria."""

    def __init__(self) -> None:
        self.rows: list[AlertDispatchRow] = []
        self.sent_aggs: list[str] = []
        self.queued_aggs: list[str] = []
        self.sends_last_hour = 0
        self.cells_counts: list[int] = []
        self.deleted: set[int] = set()
        self.comune_rule_flags: list[bool] = []

    async def insert(self, rows: Any) -> int:
        batch = list(rows)
        self.rows.extend(batch)
        return len(batch)

    async def cells(self, codes: Any, *, window: timedelta, **_: Any) -> set[str]:
        asked = set(codes)
        return {r.cell_id for r in self.rows if r.cell_id in asked}

    async def max_sent(self, codes: Any, *, day: date, **_: Any) -> dict[str, float]:
        out: dict[str, float] = {}
        for i, r in enumerate(self.rows):
            if i not in self.deleted and r.istat_code in set(codes):
                out[r.istat_code] = max(out.get(r.istat_code, 0.0), r.score)
        return out

    async def reserve(self, rows: Any) -> list[int]:
        batch = list(rows)
        start = len(self.rows)
        self.rows.extend(batch)
        return list(range(start, start + len(batch)))

    async def delete(self, ids: Any) -> None:
        self.deleted.update(ids)

    async def set_channels(self, ids: Any, channels: dict[str, bool]) -> None:
        from dataclasses import replace as _replace

        for i in ids:
            self.rows[i] = _replace(self.rows[i], channels=channels)

    async def aggregates(
        self,
        aggs: Any,
        *,
        state: str,
        channels: Any = None,
        digest_id: Any = None,
        comune_rule: bool = False,
    ) -> list[int]:
        self.cells_counts.extend(a.cells_count for a in aggs)
        self.comune_rule_flags.append(comune_rule)
        items = [a.istat_code for a in aggs]
        (self.sent_aggs if state == "sent" else self.queued_aggs).extend(items)
        return []

    async def load(self, *_: Any, **__: Any) -> int:
        return self.sends_last_hour


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> _Ledger:
    led = _Ledger()

    async def noop(*_: Any, **__: Any) -> None:
        return None

    async def no_set(*_: Any, **__: Any) -> set[str]:
        return set()

    async def no_exposure(*_: Any, **__: Any) -> dict[str, float]:
        return {}

    async def tags(*_: Any, **__: Any) -> tuple[dict[str, str], dict[str, str]]:
        return {"c1": "072006"}, {"072006": "Bari"}

    async def names(*_: Any, **__: Any) -> dict[str, str]:
        return {"c1": "Bari"}

    async def zero(*_: Any, **__: Any) -> int:
        return 0

    monkeypatch.setattr(ad, "insert_dispatches", led.insert)
    monkeypatch.setattr(ad, "cells_dispatched_within", led.cells)
    monkeypatch.setattr(ad, "record_sends", noop)
    monkeypatch.setattr(ad, "insert_aggregates", noop)
    monkeypatch.setattr(ad, "sends_last_hour", zero)
    monkeypatch.setattr(ad, "comuni_alerted_within", no_set)
    monkeypatch.setattr(ad, "comuni_queued", no_set)
    monkeypatch.setattr(ad, "_load_exposure_factors", no_exposure)
    monkeypatch.setattr(ad, "_comune_tags", tags)
    monkeypatch.setattr(ad, "_comuni_for_cells", names)
    monkeypatch.setattr(cd, "reserve_comune_dispatches", led.reserve)
    monkeypatch.setattr(cd, "set_channels", led.set_channels)
    monkeypatch.setattr(cd, "delete_dispatches", led.delete)
    monkeypatch.setattr(cd, "comune_day_max_sent", led.max_sent)
    monkeypatch.setattr(cd, "insert_aggregates", led.aggregates)
    monkeypatch.setattr(cd, "record_sends", noop)
    monkeypatch.setattr(cd, "sends_last_hour", led.load)
    monkeypatch.setattr(cd, "comuni_queued", no_set)
    monkeypatch.setattr(cd, "comuni_max_score_within", no_exposure)
    from limen.notifications import telegram_subscribers

    monkeypatch.setattr(telegram_subscribers, "active", lambda _cfg: False)
    return led


def _fetch(rows: list[ComuneAlertRow], monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fetch(*a: Any, **kw: Any) -> tuple[date, list[ComuneAlertRow]]:
        calls.append({"args": a, **kw})
        return date(2026, 12, 8), rows

    monkeypatch.setattr(cd.comune_alerts_repo, "fetch_alerts", fetch)
    return calls


def _settings(max_per_hour: int = 6) -> Settings:
    s = get_settings().model_copy(deep=True)
    s.alert.level = "comune"
    s.notifications.rate_limit.max_per_hour = max_per_hour
    s.notifications.rate_limit.enabled = True
    s.notifications.rate_limit.bypass_level = "VeryHigh"
    return s


NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


async def _send(capture: _Capture, settings: Settings, now: datetime = NOW) -> int:
    return await cd.dispatch_comune_alerts(
        NotificationDispatcher([capture]), settings, HazardType.LANDSLIDE, now=now
    )


async def test_comune_dispatches_once_per_day_until_class_rises(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = _Capture()
    s = _settings()
    _fetch([_row("072006", 0.60, True)], monkeypatch)
    assert await _send(capture, s) == 1
    assert len(capture.received) == 1
    assert capture.received[0].cells == []
    assert [r.istat_code for r in ledger.rows] == ["072006"]
    assert ledger.rows[0].cell_id is None
    assert ledger.sent_aggs == ["072006"]

    # Stesso valore, 180 minuti dopo, stesso giorno italiano: niente.
    assert await _send(capture, s, NOW + timedelta(minutes=180)) == 0
    assert await _send(capture, s, NOW + timedelta(hours=8)) == 0
    assert len(capture.received) == 1

    # Il valore scende: niente. Sale dentro la stessa classe (Alto): niente,
    # se no ogni sweep ne darebbe uno. Passa a Molto alto: riparte.
    _fetch([_row("072006", 0.58, True)], monkeypatch)
    assert await _send(capture, s, NOW + timedelta(hours=9)) == 0
    _fetch([_row("072006", 0.70, True)], monkeypatch)
    assert await _send(capture, s, NOW + timedelta(hours=9, minutes=30)) == 0
    _fetch([_row("072006", 0.80, True), _row("072007", 0.6, True)], monkeypatch)
    assert await _send(capture, s, NOW + timedelta(hours=10)) == 2
    assert len(capture.received) == 2


async def test_none_state_never_dispatched(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch(
        [_row("072006", None, None), _row("072007", 0.2, False), _row("072008", 0.9, None)],
        monkeypatch,
    )
    capture = _Capture()
    assert await _send(capture, _settings()) == 0
    assert capture.received == []
    assert ledger.rows == [] and ledger.sent_aggs == [] and ledger.queued_aggs == []


async def test_rate_limit_queues_without_dispatch_row(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch([_row("072006", 0.60, True)], monkeypatch)
    ledger.sends_last_hour = 6
    capture = _Capture()
    assert await _send(capture, _settings(max_per_hour=6)) == 0
    assert capture.received == []
    assert ledger.rows == []
    assert ledger.queued_aggs == ["072006"] and ledger.sent_aggs == []

    # Il livello oltre il bypass passa comunque.
    _fetch([_row("072009", 0.90, True)], monkeypatch)
    assert await _send(capture, _settings(max_per_hour=6)) == 1
    assert ledger.sent_aggs == ["072009"]


async def test_comune_crossing_in_this_sweep_is_dispatched_in_this_sweep(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []
    stored: list[str] = []

    async def compute(
        hazard: HazardType, day: date, horizon_h: int, now: datetime, **_: Any
    ) -> int:
        events.append("compute")
        stored.append("072006")
        return 1

    async def fake_dispatch(dispatcher: Any, settings: Any, hazard: HazardType) -> int:
        # il comune scritto da `compute` in questo giro è già leggibile
        assert stored == ["072006"]
        events.append("dispatch")
        return 1

    async def aois(_h: HazardType) -> list[str]:
        return ["aoi-x"]

    async def hazards(enabled: Any) -> list[HazardType]:
        return [HazardType.LANDSLIDE]

    async def one(**kw: Any) -> tuple[str, int]:
        events.append("score")
        return kw["aoi_id"], 1

    monkeypatch.setattr(hm.comune_alerts_repo, "compute_and_store_safe", compute)
    monkeypatch.setattr(hm, "dispatch_comune_alerts", fake_dispatch)
    monkeypatch.setattr(hm, "_aois_stale_first", aois)
    monkeypatch.setattr(hm, "_hazards_stale_first", hazards)
    monkeypatch.setattr(hm, "_score_one_aoi", one)
    s = _settings()
    deps = SimpleNamespace(
        settings=s,
        build_workflow=lambda **_: object(),
        notification_dispatcher=object(),
    )
    await hm._run_sweep(deps)
    assert events == ["score", "compute", "dispatch"]

    # Con level=cell il job non spedisce per comune.
    events.clear()
    s.alert.level = "cell"
    await hm._run_sweep(deps)
    assert events == ["score", "compute"]


async def test_cell_level_executor_skips_comune_level(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = _Capture()
    ex = _executor(capture, "comune")
    result = await ex.run(_ctx())
    assert capture.received == [] and result.dispatched_alerts == []


async def test_comune_level_executor_keeps_hard_escalation_cells(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I2: la cella in escalation cinematica parte per cella anche a `level=comune`."""
    capture = _Capture()
    ctx = _ctx()
    calm = landslide_record("c2", score=0.1, level=RiskLevel.None_, s=0.1, m=0.1)
    escalating = landslide_record(
        "c1", score=0.2, level=RiskLevel.Low, s=0.2, m=0.2, hard_escalation=True
    )
    ctx = ctx.model_copy(update={"cell_results": [calm, escalating]})
    await _executor(capture, "comune").run(ctx)
    assert len(capture.received) == 1
    assert [r.cell_id for r in ledger.rows] == ["c1"]


def _executor(capture: _Capture, level: Literal["cell", "comune"]) -> ad.AlertDispatchExecutor:
    return ad.AlertDispatchExecutor(
        dispatcher=NotificationDispatcher([capture]),
        alert_settings=AlertSettings(min_level="High", dedup_window_minutes=60, level=level),
    )


async def test_cell_level_unchanged(ledger: _Ledger) -> None:
    capture = _Capture()
    result = await _executor(capture, "cell").run(_ctx())
    assert len(capture.received) == 1
    dump = capture.received[0].model_dump(mode="json", exclude={"dispatched_at"})
    assert dump == GOLDEN_CELL_PAYLOAD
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


async def test_forecast_dispatch_sends_rows_on_any_day_of_this_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = datetime(2026, 12, 8, 14, 20, tzinfo=UTC)
    # Giorni lontani da now + 48 h (10/12): il giorno lo dice la riga.
    far = _row("072006", 0.8, True)
    other = replace(far, istat_code="072007", day=date(2026, 12, 11))
    asked: list[Any] = []

    async def fetch_run(hazard: HazardType, h: int, at: datetime) -> list[ComuneAlertRow]:
        asked.append((hazard, h, at))
        return [far, other]

    recorded: list[Any] = []

    async def max_sent(pairs: Any, **_: Any) -> dict[Any, float]:
        return {}

    async def record(rows: Any, **kw: Any) -> None:
        recorded.extend(rows)

    monkeypatch.setattr(cd.comune_alerts_repo, "fetch_run_alerts", fetch_run)
    monkeypatch.setattr(cd, "comune_max_sent", max_sent)
    monkeypatch.setattr(cd, "record_comune_dispatches", record)
    from limen.notifications import telegram_subscribers

    monkeypatch.setattr(telegram_subscribers, "active", lambda _cfg: False)
    capture = _Capture()
    n = await cd.dispatch_comune_forecast(
        NotificationDispatcher([capture]), _settings(), HazardType.LANDSLIDE, 48, run
    )
    assert n == 2
    assert asked == [(HazardType.LANDSLIDE, 48, run)]
    assert {(r[0], r[2]) for r in recorded} == {
        ("072006", date(2026, 12, 8)),
        ("072007", date(2026, 12, 11)),
    }
    assert capture.received[0].summary_it.startswith("PREVISIONE Limen")

    # Stesso comune-giorno, valore più alto ma stessa classe: non si ripete.
    windows: list[timedelta] = []

    async def already(pairs: Any, *, window: timedelta, **_: Any) -> dict[Any, float]:
        windows.append(window)
        return {("072006", date(2026, 12, 8)): 0.76}

    monkeypatch.setattr(cd, "comune_max_sent", already)
    s = _settings()
    s.forecast.dedup_window_hours = 12
    n = await cd.dispatch_comune_forecast(
        NotificationDispatcher([capture]), s, HazardType.LANDSLIDE, 48, run
    )
    assert n == 1
    # La dedup guarda dentro `FORECAST__DEDUP_WINDOW_HOURS`.
    assert windows == [timedelta(hours=12)]


async def test_forecast_comune_dispatch_honours_forecast_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fetch_run(*_: Any) -> list[ComuneAlertRow]:
        raise AssertionError("con FORECAST__ENABLED=false non si legge nemmeno")

    monkeypatch.setattr(cd.comune_alerts_repo, "fetch_run_alerts", fetch_run)
    s = _settings()
    s.forecast.enabled = False
    run = datetime(2026, 12, 8, 14, 20, tzinfo=UTC)
    assert await cd.dispatch_comune_forecast(None, s, HazardType.LANDSLIDE, 48, run) == 0


def test_class_rises_only_on_a_higher_class() -> None:
    h = HazardType.LANDSLIDE
    assert cd.class_rises(0.6, None, h)
    assert not cd.class_rises(0.74, 0.56, h)
    assert cd.class_rises(0.76, 0.74, h)
    assert not cd.class_rises(0.5, 0.6, h)


def _history_deps(level: Literal["cell", "comune"]) -> Any:
    s = _settings()
    s.alert.level = level
    return SimpleNamespace(settings=s, notification_dispatcher=object())


async def test_forecast_history_dispatches_comune_only_at_level_comune(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import forecast_history as fh

    stored: list[int] = []
    sent: list[tuple[int, datetime]] = []

    async def compute(hazard: HazardType, day: date, h: int, now: datetime, **_: Any) -> int:
        stored.append(h)
        return 1

    async def dispatch(dispatcher: Any, settings: Any, hazard: Any, h: int, at: datetime) -> int:
        sent.append((h, at))
        return 1

    monkeypatch.setattr(fh.comune_alerts_repo, "compute_and_store_safe", compute)
    monkeypatch.setattr(fh, "dispatch_comune_forecast", dispatch)
    await fh._comune_alerts(_history_deps("cell"), HazardType.LANDSLIDE, {})
    assert stored == [24, 48, 72] and sent == []
    stored.clear()
    await fh._comune_alerts(_history_deps("comune"), HazardType.LANDSLIDE, {})
    assert [h for h, _ in sent] == [24, 48, 72]
    # Lo stesso `computed_at` per tutti: è quello che `compute` ha scritto.
    assert len({at for _, at in sent}) == 1


async def test_forecast_history_dispatch_failure_does_not_stop_the_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import forecast_history as fh

    stored: list[int] = []

    async def compute(hazard: HazardType, day: date, h: int, now: datetime, **_: Any) -> int:
        stored.append(h)
        return 1

    async def boom(*_: Any, **__: Any) -> int:
        raise RuntimeError("canale rotto")

    monkeypatch.setattr(fh.comune_alerts_repo, "compute_and_store_safe", compute)
    monkeypatch.setattr(fh, "dispatch_comune_forecast", boom)
    await fh._comune_alerts(_history_deps("comune"), HazardType.LANDSLIDE, {})
    assert stored == [24, 48, 72]


async def test_forecast_monitoring_dispatches_nothing_at_level_comune(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_run(**_: Any) -> Any:
        raise AssertionError("niente previsione per cella con level=comune")

    monkeypatch.setattr(fm, "run_forecast", no_run)
    deps: Any = SimpleNamespace(settings=_settings(), notification_dispatcher=object())
    assert await fm.run_forecast_monitoring(deps) == {}


async def test_comune_sent_by_digest_today_is_not_sent_again(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fetch([_row("072006", 0.60, True), _row("072007", 0.60, True)], monkeypatch)
    asked: list[Any] = []

    async def digested(
        codes: Any, *, window: timedelta, hazard: Any, now: Any, **_: Any
    ) -> dict[str, float]:
        asked.append(window)
        return {"072006": 0.60}

    monkeypatch.setattr(cd, "comuni_max_score_within", digested)
    capture = _Capture()
    assert await _send(capture, _settings()) == 1
    assert [r.istat_code for r in ledger.rows] == ["072007"]
    # La finestra è «da mezzanotte di Roma»: le 10:00 UTC sono le 11:00.
    assert asked == [timedelta(hours=11)]


def test_endpoint_returns_rows_with_level_and_keeps_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.dependencies import _get_settings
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
    app.dependency_overrides[_get_settings] = get_settings
    r = TestClient(app).get("/api/comuni/alerts?hazard=landslide&horizon=48")
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["hazard"] is HazardType.LANDSLIDE and seen["horizon_h"] == 48
    assert "day" not in seen
    assert body["day"] == "2026-12-08"
    assert body["alert_level"] == "cell"
    assert [i["alert"] for i in body["items"]] == [True, None]
    assert [i["level"] for i in body["items"]] == ["VeryHigh", None]
    assert "measured_now" in body["items"][0]
    assert body["items"][1]["value"] is None
    assert TestClient(app).get("/api/comuni/alerts?horizon=7").status_code == 422


def test_event_payload_carries_comune_and_nullable_cell() -> None:
    from limen.core import eventi

    riga = {
        "cell_id": None,
        "istat_code": "072006",
        "aoi_id": "aoi-x",
        "hazard": "landslide",
        "level": "High",
        "score": 0.7,
        "summary": "x",
    }
    data = eventi.payload(riga, eventi.ALLERTA, 2026)
    assert data["cell_id"] is None and data["istat_code"] == "072006"
    props = eventi.catalogo()[0]["payloadSchema"]["properties"]
    assert props["cell_id"]["type"] == ["string", "null"]
    assert "istat_code" in props


def test_endpoint_serves_calm_unmeasured_now_as_unmeasured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C1: il repo serve già `alert` nullo; l'API non ci rimette una classe calma."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.dependencies import _get_settings
    from limen.api.endpoints import comune_alerts as ep

    row = replace(_row("072006", 0.1, None), measured_now=False)

    async def fetch(*_: Any, **__: Any) -> tuple[date | None, list[ComuneAlertRow]]:
        return date(2026, 12, 8), [row]

    monkeypatch.setattr(ep.comune_alerts_repo, "fetch_alerts", fetch)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[_get_settings] = get_settings
    item = TestClient(app).get("/api/comuni/alerts").json()["items"][0]
    assert item["alert"] is None
    assert item["measured_now"] is False
    assert item["level"] is None


def test_wildfire_forecast_text_does_not_talk_about_rain() -> None:
    from limen.notifications.comune_payload import forecast_summary_it

    at = datetime(2026, 12, 9, 12, tzinfo=UTC)
    rows = [_row("072006", 0.8, True)]
    fire = forecast_summary_it(HazardType.WILDFIRE, "aoi-x", 24, at, rows)
    assert "pioggia" not in fire.lower()
    assert "pioggia" in forecast_summary_it(HazardType.LANDSLIDE, "aoi-x", 24, at, rows)


async def test_comune_aggregate_has_cells_and_is_marked_and_reserved_before_send(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N0: `cells_count` > 0 (vincolo 039), e la riga di dedup c'è prima dell'invio."""
    _fetch([replace(_row("072006", 0.60, True), cells_measured=4)], monkeypatch)
    seen_at_send: list[int] = []

    class _Watch(_Capture):
        async def send(self, payload: AlertPayload) -> bool:
            seen_at_send.append(len(ledger.rows))
            return await super().send(payload)

    assert await _send(_Watch(), _settings()) == 1
    assert seen_at_send == [1]
    assert ledger.cells_counts == [4]
    assert ledger.comune_rule_flags == [True]
    assert ledger.rows[0].channels == {"capture": True}


async def test_record_failure_after_send_does_not_resend(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N0: l'aggregato che fallisce dopo l'invio non fa ripartire il comune."""

    async def boom(*_: Any, **__: Any) -> list[int]:
        raise RuntimeError("vincolo")

    monkeypatch.setattr(cd, "insert_aggregates", boom)
    _fetch([_row("072006", 0.60, True)], monkeypatch)
    capture = _Capture()
    assert await _send(capture, _settings()) == 1
    assert await _send(capture, _settings(), NOW + timedelta(hours=1)) == 0
    assert len(capture.received) == 1


async def test_digest_check_reads_only_comune_rule_aggregates(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1: la dedup del comune chiede solo gli aggregati della regola del comune."""
    asked: list[bool] = []

    async def digested(codes: Any, **kw: Any) -> dict[str, float]:
        asked.append(kw.get("comune_rule_only", False))
        return {}

    monkeypatch.setattr(cd, "comuni_max_score_within", digested)
    _fetch([_row("072006", 0.60, True)], monkeypatch)
    assert await _send(_Capture(), _settings()) == 1
    assert asked == [True]


def test_measured_now_false_when_the_comune_lags_the_latest_sweep() -> None:
    """N4: sweep fallito per una regione: le sue celle restano alle 9, misurate."""
    from limen.data.repos.comune_alerts_repo import latest_hour_measured

    h = datetime(2026, 12, 8, 9, tzinfo=UTC)
    hourly = {
        "stale": {h: 0.1},
        "fresh": {h: 0.1, h + timedelta(hours=6): 0.2},
        # A cavallo dell'ora: scritto alle 14:59 mentre lo sweep finisce alle 15:02.
        "straddle": {h + timedelta(hours=5): 0.1},
        "unmeasured": {h + timedelta(hours=6): None},
    }
    assert latest_hour_measured(hourly) == {
        "stale": False,
        "fresh": True,
        "straddle": True,
        "unmeasured": False,
    }


async def test_trigger_waits_for_the_comune_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    """N2: sweep e trigger non calcolano né spediscono i comuni insieme."""
    import asyncio

    computed: list[str] = []

    async def compute(*_: Any, **__: Any) -> int:
        computed.append("compute")
        return 1

    async def dispatch(*_: Any, **__: Any) -> int:
        return 0

    monkeypatch.setattr(hm.comune_alerts_repo, "compute_and_store_safe", compute)
    monkeypatch.setattr(hm, "dispatch_comune_alerts", dispatch)
    deps: Any = SimpleNamespace(settings=_settings(), notification_dispatcher=None)
    async with hm.comune_lock:
        task = asyncio.create_task(hm.comune_alerts_after_trigger(deps, HazardType.LANDSLIDE, NOW))
        await asyncio.sleep(0.01)
        assert computed == []
    await task
    assert computed


async def test_all_channels_failed_unreserves_and_the_next_run_sends_again(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R32: un invio fallito su tutti i canali non zittisce il comune fino a mezzanotte."""

    class _Down(_Capture):
        async def send(self, payload: AlertPayload) -> bool:
            self.received.append(payload)
            return False

    _fetch([_row("072006", 0.60, True)], monkeypatch)
    down = _Down()
    assert await _send(down, _settings()) == 0
    assert ledger.deleted == {0}
    assert ledger.sent_aggs == []
    capture = _Capture()
    assert await _send(capture, _settings(), NOW + timedelta(hours=1)) == 1
    assert len(capture.received) == 1


async def test_partial_success_counts_as_sent(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Down(_Capture):
        name = "down"

        async def send(self, payload: AlertPayload) -> bool:
            return False

    _fetch([_row("072006", 0.60, True)], monkeypatch)
    disp = NotificationDispatcher([_Capture(), _Down()])
    assert await cd.dispatch_comune_alerts(disp, _settings(), HazardType.LANDSLIDE, now=NOW) == 1
    assert ledger.deleted == set()
    assert await cd.dispatch_comune_alerts(disp, _settings(), HazardType.LANDSLIDE, now=NOW) == 0


def test_staleness_limit_is_read_per_hazard_from_the_yaml() -> None:
    from limen.core.comune_alerts import staleness_limit

    assert {h: staleness_limit(h) for h in HazardType} == {
        h: timedelta(hours=2) for h in HazardType
    }


async def test_dispatch_reads_with_the_staleness_limit(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R32: la spedizione legge con la stessa età massima, e il calmo non parte mai."""
    calls = _fetch(
        [_row("072006", 0.1, False), replace(_row("072007", 0.1, None), measured_now=False)],
        monkeypatch,
    )
    capture = _Capture()
    assert await _send(capture, _settings()) == 0
    assert capture.received == []
    assert calls[0]["max_staleness"] == timedelta(hours=2)
    assert calls[0]["only_alerting"] is True


def test_staleness_below_one_hour_is_rejected() -> None:
    """Sotto l'ora ogni comune diventerebbe «non misurato adesso» tra due giri."""
    import pytest
    from pydantic import ValidationError

    from limen.core.comune_alerts import _Staleness

    with pytest.raises(ValidationError):
        _Staleness(landslide=0.5, flood=2, wildfire=2)


async def test_comune_sent_by_digest_rises_class_and_is_sent_again(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """I4: uscito col digest ad Alto, a Molto alto riparte lo stesso giorno."""

    async def digested(codes: Any, **_: Any) -> dict[str, float]:
        return {"072006": 0.60}

    monkeypatch.setattr(cd, "comuni_max_score_within", digested)
    _fetch([_row("072006", 0.70, True)], monkeypatch)
    capture = _Capture()
    assert await _send(capture, _settings()) == 0
    _fetch([_row("072006", 0.80, True)], monkeypatch)
    assert await _send(capture, _settings(), NOW + timedelta(hours=1)) == 1
    assert [r.istat_code for r in ledger.rows] == ["072006"]


async def test_telegram_subscribers_queue_before_the_operator_dedup(
    ledger: _Ledger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gli iscritti si accodano prima della dedup degli operatori, con la
    finestra del giorno italiano: la loro dedup per chat fa il resto."""
    from limen.notifications import telegram_subscribers

    enqueued: list[tuple[list[str], timedelta]] = []

    async def enqueue(alerts: Any, **kw: Any) -> int:
        enqueued.append(([a.istat_code for a in alerts], kw["window"]))
        return len(alerts)

    monkeypatch.setattr(telegram_subscribers, "active", lambda _cfg: True)
    monkeypatch.setattr(telegram_subscribers, "enqueue_comuni", enqueue)
    _fetch([_row("072006", 0.60, True)], monkeypatch)
    capture = _Capture()
    assert await _send(capture, _settings()) == 1
    # Tre ore dopo, stessa classe: niente email, ma gli iscritti si riaccodano
    # (la dedup per chat in `telegram_deliveries` li tiene fermi).
    later = NOW + timedelta(hours=3)
    assert await _send(capture, _settings(), later) == 0
    assert [codes for codes, _ in enqueued] == [["072006"], ["072006"]]
    day_start = comune_alerts_repo.day_bounds(comune_alerts_repo.rome_today(later))[0]
    assert enqueued[-1][1] == later - day_start


async def test_forecast_all_channels_failed_is_not_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Come R32 per la previsione: tutti i canali giù non registra; ``{}`` sì."""

    class _Down(_Capture):
        async def send(self, payload: AlertPayload) -> bool:
            return False

    async def fetch_run(*_: Any) -> list[ComuneAlertRow]:
        return [_row("072006", 0.8, True)]

    async def max_sent(pairs: Any, **_: Any) -> dict[Any, float]:
        return {}

    recorded: list[Any] = []

    async def record(rows: Any, **kw: Any) -> None:
        recorded.append(kw["channels"])

    monkeypatch.setattr(cd.comune_alerts_repo, "fetch_run_alerts", fetch_run)
    monkeypatch.setattr(cd, "comune_max_sent", max_sent)
    monkeypatch.setattr(cd, "record_comune_dispatches", record)
    from limen.notifications import telegram_subscribers

    monkeypatch.setattr(telegram_subscribers, "active", lambda _cfg: False)
    run = datetime(2026, 12, 8, 14, 20, tzinfo=UTC)
    down = NotificationDispatcher([_Down()])
    assert await cd.dispatch_comune_forecast(down, _settings(), HazardType.LANDSLIDE, 48, run) == 0
    assert recorded == []
    assert await cd.dispatch_comune_forecast(None, _settings(), HazardType.LANDSLIDE, 48, run) == 1
    assert recorded == [{}]


@pytest.mark.parametrize("level", ["cell", "comune"])
def test_endpoint_serves_the_configured_alert_level(
    monkeypatch: pytest.MonkeyPatch, level: Literal["cell", "comune"]
) -> None:
    """R34: la SPA scrive «In allerta» solo con `ALERT__LEVEL=comune`, e lo sa da qui."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.dependencies import _get_settings
    from limen.api.endpoints import comune_alerts as ep

    async def fetch(*_: Any, **__: Any) -> tuple[date | None, list[ComuneAlertRow]]:
        return date(2026, 12, 8), [_row("072006", 0.8, True)]

    monkeypatch.setattr(ep.comune_alerts_repo, "fetch_alerts", fetch)
    s = get_settings().model_copy(deep=True)
    s.alert.level = level
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[_get_settings] = lambda: s
    assert TestClient(app).get("/api/comuni/alerts").json()["alert_level"] == level


# ---------------------------------------------------------------------------
# Una cella «non misurato» non allerta e non conta fra le alte (#712)
# ---------------------------------------------------------------------------
_PIOGGIA_NON_LETTA = NEUTRAL_METEO.model_copy(update={"segnali": {"pioggia": False}})


def _non_misurata(
    cell_id: str, level: RiskLevel = RiskLevel.Moderate, *, hard_escalation: bool = False
) -> CellRiskRecord:
    return landslide_record(
        cell_id,
        score=0.5 if level is RiskLevel.Moderate else 0.8,
        level=level,
        s=0.9,
        m=0.5,
        meteo_terms=_PIOGGIA_NON_LETTA,
        hard_escalation=hard_escalation,
    )


def _ctx_con(cells: list[CellRiskRecord]) -> MonitoringContext:
    return _ctx().with_update(cell_ids=tuple(c.cell_id for c in cells), cell_results=cells)


async def test_una_cella_non_misurata_non_allerta(ledger: _Ledger) -> None:
    cella = _non_misurata("c1")
    assert not cella.breakdown.measured()
    capture = _Capture()
    executor = ad.AlertDispatchExecutor(
        dispatcher=NotificationDispatcher([capture]),
        alert_settings=AlertSettings(min_level="Moderate", dedup_window_minutes=60, level="cell"),
    )
    await executor.run(_ctx_con([cella]))
    assert capture.received == []
    assert ledger.rows == []

    # La stessa cella misurata allerta: è il «non misurato» a fermarla.
    misurata = cella.model_copy(
        update={"breakdown": cella.breakdown.model_copy(update={"meteo_terms": NEUTRAL_METEO})}
    )
    await executor.run(_ctx_con([misurata]))
    assert len(capture.received) == 1


async def test_l_escalation_cinematica_allerta_anche_senza_pioggia(ledger: _Ledger) -> None:
    capture = _Capture()
    await _executor(capture, "cell").run(
        _ctx_con([_non_misurata("c1", RiskLevel.High, hard_escalation=True)])
    )
    assert len(capture.received) == 1


async def test_la_previsione_non_allerta_su_una_cella_non_misurata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings().model_copy(deep=True)
    settings.alert.level = "cell"
    settings.forecast.min_level = "Moderate"
    settings.hazards.enabled = [HazardType.LANDSLIDE]

    async def run(**kw: Any) -> ForecastRun:
        return ForecastRun(
            aoi_id=kw["aoi_id"],
            horizon_h=kw["horizon_h"],
            valuation_time=NOW,
            cell_results=[_non_misurata("c1")],
        )

    async def aois() -> list[str]:
        return ["aoi-x"]

    class _NoDispatch:
        async def dispatch(self, _payload: Any) -> dict[str, bool]:
            raise AssertionError("una cella non misurata non è un'allerta prevista")

    monkeypatch.setattr(fm, "run_forecast", run)
    monkeypatch.setattr(fm, "list_aoi_ids", aois)
    monkeypatch.setattr(fm, "check_scorable", lambda _h: None)
    deps: Any = SimpleNamespace(settings=settings, notification_dispatcher=_NoDispatch())
    assert await fm.run_forecast_monitoring(deps) == {"aoi-x": 0}


async def test_a_forecast_that_no_channel_delivered_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings().model_copy(deep=True)
    settings.alert.level = "cell"
    settings.forecast.min_level = "High"
    settings.hazards.enabled = [HazardType.LANDSLIDE]
    recorded: list[dict[str, bool]] = []

    async def run(**kw: Any) -> ForecastRun:
        return ForecastRun(
            aoi_id=kw["aoi_id"],
            horizon_h=kw["horizon_h"],
            valuation_time=NOW,
            cell_results=[landslide_record("c1", score=0.8, level=RiskLevel.High, s=0.8, m=0.8)],
        )

    async def aois() -> list[str]:
        return ["aoi-x"]

    async def within(*_: Any, **__: Any) -> bool:
        return bool(recorded)

    async def record(*, channels: dict[str, bool], **_: Any) -> None:
        recorded.append(channels)

    monkeypatch.setattr(fm, "run_forecast", run)
    monkeypatch.setattr(fm, "list_aoi_ids", aois)
    monkeypatch.setattr(fm, "check_scorable", lambda _h: None)
    monkeypatch.setattr(fm, "dispatched_within", within)
    monkeypatch.setattr(fm, "record_dispatch", record)

    class _Switch:
        def __init__(self) -> None:
            self.outcomes = {"telegram": False, "email": False}
            self.sent = 0

        async def dispatch(self, _payload: Any) -> dict[str, bool]:
            self.sent += 1
            return dict(self.outcomes)

    switch = _Switch()
    deps: Any = SimpleNamespace(settings=settings, notification_dispatcher=switch)

    await fm.run_forecast_monitoring(deps)
    assert recorded == []

    switch.outcomes["telegram"] = True
    await fm.run_forecast_monitoring(deps)
    assert recorded == [{"telegram": True, "email": False}]

    await fm.run_forecast_monitoring(deps)
    assert switch.sent == 2


class _StubEngine:
    def __init__(self, scores: dict[str, RiskScore[HazardBreakdown]]) -> None:
        self._scores = scores

    def score(self, bundle: Any) -> RiskScore[HazardBreakdown]:
        return self._scores[bundle.cell_id]

    def score_many(self, bundles: Any) -> list[RiskScore[HazardBreakdown]]:
        return [self.score(b) for b in bundles]


async def test_l_aggregato_non_conta_le_celle_non_misurate() -> None:
    celle = [
        _non_misurata("c-grigia", RiskLevel.High),
        landslide_record("c-alta", score=0.7, level=RiskLevel.High, s=0.8, m=0.8),
    ]
    engine: Any = _StubEngine(
        {
            c.cell_id: RiskScore(
                score=c.score, level=c.level, breakdown=c.breakdown, model_version="test"
            )
            for c in celle
        }
    )
    ctx = MonitoringContext(
        aoi_id="aoi-x",
        valuation_time=NOW,
        cell_ids=("c-grigia", "c-alta"),
        static_by_cell={"c-alta": StaticFactors(cell_id="c-alta", slope_deg=12.0)},
    )
    out = await RiskScoringExecutor(engine=engine).run(ctx)
    assert out.assessment is not None
    assert out.assessment.cells_high_or_above == 1
    assert [c.cell_id for c in out.assessment.top_cells] == ["c-alta"]
    # Le celle restano tutte nei risultati: si persistono, in grigio.
    assert {r.cell_id for r in out.cell_results} == {"c-grigia", "c-alta"}


def _flood_record(cell_id: str, *, rain_mm: float | None) -> CellRiskRecord:
    return CellRiskRecord(
        cell_id=cell_id,
        hazard_type=HazardType.FLOOD,
        score=0.8,
        level=RiskLevel.High,
        breakdown=FloodBreakdown(
            susceptibility=0.8, pluvial=1.0, fluvial=0.0, rain_mm=rain_mm, discharge_ratio=None
        ),
    )


async def test_una_cella_alluvione_non_misurata_non_allerta(ledger: _Ledger) -> None:
    """`alertable` non guarda il pericolo: chiede al breakdown, e una cella
    d'alluvione senza pioggia né portata (un buco nella finestra, #713) resta
    fuori dalle allerte come quella di frana."""
    grigia = _flood_record("f1", rain_mm=None)
    assert not alertable(grigia)
    capture = _Capture()
    await _executor(capture, "cell").run(_ctx_con([grigia]))
    assert capture.received == []

    misurata = _flood_record("f1", rain_mm=150.0)
    assert alertable(misurata)
    await _executor(capture, "cell").run(_ctx_con([misurata]))
    assert len(capture.received) == 1
