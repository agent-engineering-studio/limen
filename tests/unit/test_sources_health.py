"""«Salute delle sorgenti» (#842): stato per fonte, cosa alimenta, celle non misurate."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest

from limen.core import salute as rules
from limen.core.models.hazard import HazardType
from limen.data.repos import salute_repo
from limen.data.repos.job_runs_repo import JobRun
from limen.data.repos.salute_repo import Misurate, RigaFonte
from limen.integrations import _http, salute

_T = datetime(2026, 12, 7, 12, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    salute.svuota()
    monkeypatch.setattr(salute, "_host_open_meteo_locali", lambda: frozenset({"openmeteo"}))


async def test_the_http_status_of_the_error_reaches_the_registry() -> None:
    def _answer(req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as cli:
        with pytest.raises(httpx.HTTPStatusError):
            await _http.fetch_with_retry(
                "GET", "https://flood-api.open-meteo.com/v1/flood", client=cli, max_attempts=1
            )
    assert salute.svuota()["glofas"].stato_http == 503


async def test_a_source_that_does_not_answer_has_no_http_status() -> None:
    def _answer(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("rifiutata", request=req)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_answer)) as cli:
        with pytest.raises(httpx.ConnectError):
            await _http.fetch_with_retry("GET", "http://openmeteo:8080/v1/forecast", client=cli)
    esito = salute.svuota()["openmeteo_locale"]
    assert esito.errore is not None and esito.stato_http is None


def test_every_source_says_what_it_feeds() -> None:
    for f in salute.FONTI.values():
        assert f.feeds, f.id
    # Una fonte statica non decide mai se una cella è misurata.
    assert not any(a.decides_measured for f in salute.FONTI.values() if f.statica for a in f.feeds)


def test_a_source_never_called_is_unknown_not_ok() -> None:
    assert rules.source_status(None) == "unknown"
    assert rules.source_status(RigaFonte("dpc", None, None, None)) == "unknown"
    assert rules.source_status(RigaFonte("dpc", _T, None, None)) == "ok"
    assert rules.source_status(RigaFonte("dpc", _T - timedelta(hours=1), _T, "x", 429)) == "error"
    assert rules.source_status(RigaFonte("dpc", _T, _T - timedelta(hours=1), "x", 429)) == "ok"


def test_unmeasured_cells_go_only_to_a_failing_source_that_decides_the_measure() -> None:
    rows = [
        RigaFonte("openmeteo", _T - timedelta(hours=3), _T, "Quota esaurita (429)", 429),
        RigaFonte("ingv", None, _T, "La fonte risponde con un errore del server (502).", 502),
        RigaFonte("glofas", _T, None, None),
        RigaFonte("sconosciuta", _T, None, None),
    ]
    cells = {
        "wildfire": Misurate(1_000, 312_550),
        "landslide": Misurate(200, 312_550),
        "flood": Misurate(0, 312_550),
    }
    municipalities = {"wildfire": Misurate(80, 7_800), "landslide": Misurate(10, 7_800)}
    sources, coverage = rules.sources_report(rows, cells, municipalities, now=_T)

    by_id = {s.id: s for s in sources}
    assert list(by_id) == list(salute.FONTI)
    assert by_id["dpc"].status == "unknown" and by_id["dpc"].last_ok is None
    assert by_id["glofas"].status == "ok"
    om = by_id["openmeteo"]
    assert om.status == "error" and om.http_status == 429
    fire = next(x for x in om.feeds if x.hazard is HazardType.WILDFIRE)
    assert fire.likely_cause and fire.component == "fwi"
    assert fire.cells == rules.Count(1_000, 312_550)
    assert fire.municipalities == rules.Count(80, 7_800)
    # Nessuna cella alluvione non misurata: nessuna causa, e nessuno zero inventato.
    water = next(x for x in om.feeds if x.hazard is HazardType.FLOOD)
    assert not water.likely_cause and water.cells is None
    # INGV giù muove E, un termine additivo: non lascia la frana non misurata.
    assert not any(x.likely_cause for x in by_id["ingv"].feeds)

    by_hazard = {c.hazard: c for c in coverage}
    assert by_hazard[HazardType.WILDFIRE].likely_causes == ["openmeteo"]
    assert by_hazard[HazardType.LANDSLIDE].likely_causes == ["openmeteo"]
    assert by_hazard[HazardType.FLOOD].likely_causes == []
    # Il rollup per comune che manca è ignoto, non zero.
    assert by_hazard[HazardType.FLOOD].municipalities is None


def test_no_assessment_means_no_coverage_row() -> None:
    sources, coverage = rules.sources_report([], {}, {}, now=_T)
    assert coverage == []
    assert all(s.status == "unknown" for s in sources)
    assert all(f.cells is None for s in sources for f in s.feeds)


def test_the_endpoint_is_public_and_has_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.endpoints import sources as ep

    async def _rows() -> list[RigaFonte]:
        return [RigaFonte("openmeteo", None, _T, "Quota esaurita (429)", 429)]

    async def _cells(region: str | None = None) -> dict[str, Misurate]:
        return {"wildfire": Misurate(5, 10)}

    async def _municipalities(region: str | None = None) -> dict[str, Misurate]:
        return {}

    async def _no_canary(job_id: str, scope: str) -> None:
        return None

    monkeypatch.setattr(ep.job_runs_repo, "latest_in_scope", _no_canary)
    monkeypatch.setattr(ep.salute_repo, "fonti", _rows)
    monkeypatch.setattr(ep.salute_repo, "misurate", _cells)
    monkeypatch.setattr(ep.salute_repo, "comuni_misurati", _municipalities)

    app = FastAPI()
    app.include_router(ep.router)
    r = TestClient(app).get("/api/sources/health")
    assert r.status_code == 200
    body = r.json()
    om = next(s for s in body["sources"] if s["id"] == "openmeteo")
    assert om["status"] == "error" and om["http_status"] == 429
    fire = next(f for f in om["feeds"] if f["hazard"] == "wildfire")
    assert fire["cells"] == {"unmeasured": 5, "total": 10}
    assert fire["municipalities"] is None
    assert body["weather_consumers"] is None and body["region"] is None
    assert body["coverage"] == [
        {
            "hazard": "wildfire",
            "cells": {"unmeasured": 5, "total": 10},
            "municipalities": None,
            "likely_causes": ["openmeteo"],
        }
    ]


# ---------------------------------------------------------------------------
# Cadenza attesa e «in ritardo» (#848)
# ---------------------------------------------------------------------------


def _cfg(**sources: int | None) -> rules.CadenceConfig:
    return rules.CadenceConfig(
        version=1,
        grace_factor=3,
        sources={k: rules.SourceCadence(cadence_minutes=v, why="test") for k, v in sources.items()},
    )


def test_every_source_has_a_cadence_entry_or_an_explicit_null() -> None:
    cfg = rules.cadence_config()
    assert set(cfg.sources) == set(salute.FONTI), (
        "ogni fonte di FONTI ha una voce in config/sources_cadence.yaml "
        "(anche `cadence_minutes: null` col motivo), e nessuna voce è orfana"
    )
    assert all(c.why.strip() for c in cfg.sources.values())


def test_a_source_older_than_cadence_times_grace_is_stale() -> None:
    after = timedelta(hours=3)
    ok = RigaFonte("dpc", _T - timedelta(hours=2, minutes=59), None, None)
    old = RigaFonte("dpc", _T - timedelta(hours=3, minutes=1), None, None)
    assert rules.source_status(ok, stale_after=after, now=_T) == "ok"
    assert rules.source_status(old, stale_after=after, now=_T) == "stale"
    # Senza cadenza, il comportamento di prima: mai in ritardo.
    assert rules.source_status(old, stale_after=None, now=_T) == "ok"


def test_error_wins_over_stale_and_unknown_is_never_stale() -> None:
    after = timedelta(hours=1)
    failing = RigaFonte("dpc", _T - timedelta(days=2), _T - timedelta(days=1), "x", 503)
    assert rules.source_status(failing, stale_after=after, now=_T) == "error"
    assert rules.source_status(None, stale_after=after, now=_T) == "unknown"
    never = RigaFonte("dpc", None, None, None)
    assert rules.source_status(never, stale_after=after, now=_T) == "unknown"


def test_report_marks_stale_from_the_config_and_counts_it_as_a_cause() -> None:
    rows = [
        RigaFonte("openmeteo_locale", _T - timedelta(hours=5), None, None),
        RigaFonte("glofas", _T - timedelta(hours=5), None, None),
        RigaFonte("openmeteo", _T - timedelta(days=30), None, None),
    ]
    cells = {"wildfire": Misurate(10, 100)}
    cfg = _cfg(openmeteo_locale=60, glofas=1440, openmeteo=None)
    sources, coverage = rules.sources_report(rows, cells, {}, now=_T, cadences=cfg)
    by_id = {s.id: s for s in sources}
    loc = by_id["openmeteo_locale"]
    assert loc.status == "stale"
    assert loc.cadence_minutes == 60 and loc.stale_after_minutes == 180
    assert by_id["glofas"].status == "ok"
    # Cadenza esplicitamente nulla: mai in ritardo.
    assert by_id["openmeteo"].status == "ok" and by_id["openmeteo"].stale_after_minutes is None
    # Fonte senza voce (qui `dpc`): nessuna cadenza, comportamento di prima.
    assert by_id["dpc"].status == "unknown" and by_id["dpc"].cadence_minutes is None
    fire = next(x for x in loc.feeds if x.hazard is HazardType.WILDFIRE)
    assert fire.likely_cause and fire.cells == rules.Count(10, 100)
    assert coverage[0].likely_causes == ["openmeteo_locale"]


# ---------------------------------------------------------------------------
# Completezza per consumatore dall'ultimo canary (#862)
# ---------------------------------------------------------------------------


def _run(status: str, metrics: dict[str, object]) -> JobRun:
    return JobRun(
        id=1,
        job_id="limen-nightly",
        scope="weather.canary",
        started_at=_T,
        finished_at=_T + timedelta(seconds=30),
        status=status,
        metrics=dict(metrics),
        error=None,
        host="worker",
    )


def test_no_canary_run_is_none() -> None:
    assert rules.weather_consumers(None) is None


def test_canary_failing_probes_map_to_their_consumers() -> None:
    out = rules.weather_consumers(_run("ok", {"failing": ["archive-cerra"], "avviso": True}))
    assert out is not None and out.status == "warn"
    by_probe = {c.probe: c for c in out.consumers}
    assert by_probe["archive-cerra"].status == "failing"
    assert by_probe["sweep"].status == "ok" and by_probe["sweep"].required
    assert "cerra" in by_probe["archive-cerra"].consumer


def test_a_canary_without_results_says_unknown_never_ok() -> None:
    for run in (
        _run("error", {"reason": "timed out after 60s"}),
        _run("skipped", {"reason": "budget esaurito"}),
    ):
        out = rules.weather_consumers(run)
        assert out is not None
        assert {c.status for c in out.consumers} == {"unknown"}


def test_the_endpoint_passes_the_region_and_the_canary(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.endpoints import sources as ep

    seen: list[str | None] = []

    async def _rows() -> list[RigaFonte]:
        return []

    async def _cells(region: str | None = None) -> dict[str, Misurate]:
        seen.append(region)
        return {"flood": Misurate(1, 4)}

    async def _municipalities(region: str | None = None) -> dict[str, Misurate]:
        seen.append(region)
        return {}

    async def _canary(job_id: str, scope: str) -> JobRun:
        assert (job_id, scope) == ("limen-nightly", "weather.canary")
        return _run("ok", {"failing": ["marine"]})

    monkeypatch.setattr(ep.salute_repo, "fonti", _rows)
    monkeypatch.setattr(ep.salute_repo, "misurate", _cells)
    monkeypatch.setattr(ep.salute_repo, "comuni_misurati", _municipalities)
    monkeypatch.setattr(ep.job_runs_repo, "latest_in_scope", _canary)

    app = FastAPI()
    app.include_router(ep.router)
    client = TestClient(app)
    body = client.get("/api/sources/health", params={"region": "it-puglia"}).json()
    assert seen == ["it-puglia", "it-puglia"] and body["region"] == "it-puglia"
    marine = next(c for c in body["weather_consumers"]["consumers"] if c["probe"] == "marine")
    assert marine["status"] == "failing"
    for s in body["sources"]:
        assert "cadence_minutes" in s and "stale_after_minutes" in s
    assert client.get("/api/sources/health", params={"region": "x; DROP"}).status_code == 422


class _Conn:
    def __init__(self, fail_on: str | None = None) -> None:
        self.fail_on = fail_on
        self.many: list[tuple[str, list[Any]]] = []
        self.fetches: list[tuple[str, tuple[Any, ...]]] = []
        self.rows: list[list[dict[str, Any]]] = []

    def _check(self, sql: str) -> None:
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("relation does not exist")

    async def executemany(self, sql: str, args: list[Any]) -> None:
        self._check(sql)
        self.many.append((sql, args))

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self._check(sql)
        self.fetches.append((sql, args))
        return self.rows.pop(0) if self.rows else []

    async def execute(self, sql: str, *args: Any) -> str:
        self._check(sql)
        return "DELETE 12"


class _Acq:
    def __init__(self, conn: _Conn) -> None:
        self.conn = conn

    async def __aenter__(self) -> _Conn:
        return self.conn

    async def __aexit__(self, *_: object) -> None:
        return None


async def test_the_flush_appends_one_event_per_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(conn))
    errore_alle = _T + timedelta(minutes=1)
    await salute_repo.riversa(
        {
            "dpc": salute.Esito(_T, errore_alle, "Quota esaurita (429)", 429),
            "ingv": salute.Esito(ultimo_ok=_T),
        }
    )
    assert "salute_fonti" in conn.many[0][0]
    sql, rows = conn.many[1]
    assert "source_health_events" in sql
    assert sorted(rows, key=lambda r: (r[0], r[2])) == [
        ("dpc", errore_alle, "error", 429, "Quota esaurita (429)"),
        ("dpc", _T, "ok", None, None),
        ("ingv", _T, "ok", None, None),
    ]


async def test_a_failing_history_write_never_breaks_the_flush(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _Conn(fail_on="source_health_events")
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(conn))
    await salute_repo.riversa({"dpc": salute.Esito(ultimo_ok=_T)})
    assert len(conn.many) == 1 and "salute_fonti" in conn.many[0][0]


async def test_an_empty_registry_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(conn))
    await salute_repo.riversa({})
    assert conn.many == []


async def test_the_history_reads_days_and_recent_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()
    conn.rows = [
        [
            {"giorno": date(2026, 12, 6), "ok": 0, "errori": 0},
            {"giorno": date(2026, 12, 7), "ok": 30, "errori": 2},
        ],
        [{"at": _T, "http_status": 503, "detail": "giù"}],
    ]
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(conn))
    st = await salute_repo.storico("dpc", 2)
    assert st.giorni == [
        salute_repo.GiornoFonte(date(2026, 12, 6), 0, 0),
        salute_repo.GiornoFonte(date(2026, 12, 7), 30, 2),
    ]
    assert st.errori == [salute_repo.ErroreFonte(_T, 503, "giù")]
    assert conn.fetches[0][1] == ("dpc", 2)


async def test_an_unreadable_history_is_empty_not_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _Conn(fail_on="source_health_events")
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(conn))
    assert await salute_repo.storico("dpc", 7) == salute_repo.StoricoFonte([], [])
    assert await salute_repo.purga_storico(30) == 0


async def test_the_purge_counts_the_deleted_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(salute_repo, "acquire", lambda: _Acq(_Conn()))
    assert await salute_repo.purga_storico(30) == 12


def _history_client(monkeypatch: pytest.MonkeyPatch) -> Any:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from limen.api.endpoints import sources as ep

    async def _storico(fonte: str, giorni: int) -> salute_repo.StoricoFonte:
        return salute_repo.StoricoFonte(
            [salute_repo.GiornoFonte(date(2026, 12, 7), 3, 1)],
            [salute_repo.ErroreFonte(_T, 429, "Quota esaurita (429)")],
        )

    monkeypatch.setattr(ep.salute_repo, "storico", _storico)
    app = FastAPI()
    app.include_router(ep.router)
    return TestClient(app)


def test_the_history_endpoint_returns_days_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _history_client(monkeypatch).get("/api/sources/health/dpc/history?days=7")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "dpc"
    assert body["days"] == [{"day": "2026-12-07", "ok": 3, "errors": 1}]
    assert body["recent_errors"][0]["http_status"] == 429


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/api/sources/health/nessuna/history", 404),
        ("/api/sources/health/dpc/history?days=0", 422),
        ("/api/sources/health/dpc/history?days=31", 422),
    ],
)
def test_the_history_endpoint_is_bounded(
    monkeypatch: pytest.MonkeyPatch, path: str, status: int
) -> None:
    assert _history_client(monkeypatch).get(path).status_code == status
