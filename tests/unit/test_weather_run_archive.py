"""L'archivio delle corse emesse (#855): solo aggiunte, atomico, idempotente."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from limen.cli import weather_archive
from limen.config.settings import get_settings
from limen.integrations.openmeteo import client as meteo_client
from limen.integrations.openmeteo import run_archive as ra

RUN = datetime(2026, 12, 7, 12, tzinfo=UTC)
URL = "http://openmeteo:8080/v1/forecast"
RETRIEVED = datetime(2026, 12, 7, 21, 16, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _settings_pulite(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Il profilo (#862) vince sugli URL singoli che questi test impostano.
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _write(
    root: Path, series: dict[ra.Node, list[float | None]], start: str = "2026-12-07T12:00"
) -> int:
    return ra.write_run(
        root, "ecmwf_ifs025", RUN, start=start, series=series, source=URL, retrieved_at=RETRIEVED
    )


def test_il_reticolo_italia_e_quello_del_poc() -> None:
    nodes = ra.grid_nodes()
    assert len(nodes) == 53 * 51
    assert nodes[0] == (6.0, 35.0)
    assert nodes[-1] == (19.0, 47.5)
    assert (16.75, 41.0) in nodes


def test_le_corse_candidate_sono_ogni_sei_ore_dalla_piu_vecchia() -> None:
    now = datetime(2026, 12, 7, 22, 30, tzinfo=UTC)
    assert ra.candidate_runs(now, 20) == [
        datetime(2026, 12, 7, 6, tzinfo=UTC),
        datetime(2026, 12, 7, 12, tzinfo=UTC),
        datetime(2026, 12, 7, 18, tzinfo=UTC),
    ]


def test_il_percorso_e_per_modello_e_corsa(tmp_path: Path) -> None:
    assert ra.run_path(tmp_path, "ecmwf_ifs025", RUN) == (
        tmp_path / "ecmwf_ifs025" / "2026" / "12" / "07" / "1200Z.json.gz"
    )


def test_un_nodo_gia_scritto_non_si_riscrive(tmp_path: Path) -> None:
    assert _write(tmp_path, {(16.75, 41.0): [None, 1.0, 2.0]}) == 1
    # Stesso nodo con valori diversi: non si sovrascrive, è solo un'aggiunta.
    assert _write(tmp_path, {(16.75, 41.0): [None, 9.0, 9.0]}) == 0
    assert _write(tmp_path, {(9.0, 44.5): [None, 0.0, 0.5]}) == 1

    stored = ra.read_run(tmp_path, "ecmwf_ifs025", RUN)
    assert stored is not None
    assert stored.nodes == {"16.7500,41.0000": [None, 1.0, 2.0], "9.0000,44.5000": [None, 0.0, 0.5]}
    assert [r["nodes"] for r in stored.retrievals] == [1, 1]
    assert stored.retrievals[0]["retrieved_at"] == "2026-12-07T21:16:00+00:00"


def test_una_serie_tutta_nulla_non_entra(tmp_path: Path) -> None:
    """Mancante non è zero: un nodo senza valori resta da chiedere."""
    assert _write(tmp_path, {(16.75, 41.0): [None, None]}) == 0
    assert not ra.run_path(tmp_path, "ecmwf_ifs025", RUN).exists()


def test_un_inizio_diverso_e_un_errore(tmp_path: Path) -> None:
    _write(tmp_path, {(16.75, 41.0): [0.0]})
    with pytest.raises(ValueError, match="inizio"):
        _write(tmp_path, {(9.0, 44.5): [0.0]}, start="2026-12-07T13:00")


def test_la_scrittura_non_lascia_temporanei(tmp_path: Path) -> None:
    _write(tmp_path, {(16.75, 41.0): [0.0, 1.0]})
    folder = ra.run_path(tmp_path, "ecmwf_ifs025", RUN).parent
    assert [p.name for p in folder.iterdir()] == ["1200Z.json.gz"]
    doc = json.loads(gzip.decompress(ra.run_path(tmp_path, "ecmwf_ifs025", RUN).read_bytes()))
    assert doc["schema"] == ra.SCHEMA
    assert doc["run"] == "2026-12-07T12:00Z"
    assert doc["variable"] == "precipitation"


def test_un_file_corrotto_va_in_quarantena(tmp_path: Path) -> None:
    path = ra.run_path(tmp_path, "ecmwf_ifs025", RUN)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"non gzip")
    assert ra.read_run(tmp_path, "ecmwf_ifs025", RUN) is None

    assert _write(tmp_path, {(16.75, 41.0): [0.0, 1.0]}) == 1
    names = sorted(p.name for p in path.parent.iterdir())
    assert names == ["1200Z.json.gz", "1200Z.json.gz.20261207T211600.corrupt"]


def test_la_retention_toglie_solo_le_corse_vecchie(tmp_path: Path) -> None:
    for run in (RUN - timedelta(days=40), RUN - timedelta(days=10), RUN):
        ra.write_run(
            tmp_path,
            "ecmwf_ifs025",
            run,
            start=run.strftime("%Y-%m-%dT%H:%M"),
            series={(16.75, 41.0): [0.0]},
            source=URL,
            retrieved_at=RETRIEVED,
        )
    older_than = RUN - timedelta(days=30)

    listed = ra.prune(tmp_path, "ecmwf_ifs025", older_than=older_than, dry_run=True)
    assert len(listed) == 1
    assert listed[0].exists()

    removed = ra.prune(tmp_path, "ecmwf_ifs025", older_than=older_than)
    assert removed == listed
    assert not removed[0].exists()
    assert not removed[0].parent.exists()
    assert ra.read_run(tmp_path, "ecmwf_ifs025", RUN - timedelta(days=10)) is not None
    assert ra.read_run(tmp_path, "ecmwf_ifs025", RUN) is not None


def _point(values: list[float | None]) -> dict[str, Any]:
    times = [(RUN + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(len(values))]
    return {"hourly": {"time": times, "precipitation": values}}


class _Instance:
    """Un'istanza finta: risponde come la 1.6.0 misurata il 7/12/2026."""

    def __init__(self, available: set[str]) -> None:
        self.available = available
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        run = request.url.params["run"]
        lats = request.url.params["latitude"].split(",")
        if run not in self.available:
            if len(lats) > 1:
                return httpx.Response(
                    200,
                    text="Unexpected error while streaming data: modelRunUnavailable(model: x)",
                )
            return httpx.Response(
                400, json={"error": True, "reason": "The requested model run is not available."}
            )
        points = [_point([None, 0.0, float(i)]) for i in range(len(lats))]
        return httpx.Response(200, json=points if len(points) > 1 else points[0])


async def test_la_corsa_assente_non_e_un_guasto() -> None:
    instance = _Instance(available=set())
    async with httpx.AsyncClient(transport=httpx.MockTransport(instance)) as http:
        many = await ra.fetch_run(
            URL, "ecmwf_ifs025", RUN, [(6.0, 35.0), (6.25, 35.0)], hours=3, client=http
        )
        one = await ra.fetch_run(URL, "ecmwf_ifs025", RUN, [(6.0, 35.0)], hours=3, client=http)
    assert many == "unavailable"
    assert one == "unavailable"
    params = instance.requests[0].url.params
    assert params["run"] == "2026-12-07T12:00"
    assert params["forecast_hours"] == "3"
    assert params["cell_selection"] == "nearest"


async def test_un_errore_dell_istanza_degrada_a_none() -> None:
    def broken(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": True, "reason": "Not Found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(broken)) as http:
        assert (
            await ra.fetch_run(URL, "ecmwf_ifs025", RUN, [(6.0, 35.0)], hours=3, client=http)
            is None
        )


async def test_rilanciato_non_chiede_niente(tmp_path: Path) -> None:
    instance = _Instance(available={"2026-12-07T06:00", "2026-12-07T12:00"})
    nodes = ra.grid_nodes((6.0, 35.0, 6.5, 35.25))
    now = datetime(2026, 12, 7, 22, tzinfo=UTC)
    async with httpx.AsyncClient(transport=httpx.MockTransport(instance)) as http:
        first = await ra.archive_runs(
            url=URL,
            root=tmp_path,
            models=["ecmwf_ifs025"],
            nodes=nodes,
            hours=3,
            lookback_hours=20,
            now=now,
            client=http,
        )
        calls = len(instance.requests)
        second = await ra.archive_runs(
            url=URL,
            root=tmp_path,
            models=["ecmwf_ifs025"],
            nodes=nodes,
            hours=3,
            lookback_hours=20,
            now=now,
            client=http,
        )
    assert [(o.run.hour, o.status, o.nodes_added) for o in first] == [
        (6, "archived", 6),
        (12, "archived", 6),
        (18, "unavailable", 0),
    ]
    assert [o.status for o in second] == ["complete", "complete", "unavailable"]
    assert len(instance.requests) == calls + 1
    # I byte scritti sono la dimensione della corsa riscritta.
    assert (
        first[0].bytes_written == ra.run_path(tmp_path, "ecmwf_ifs025", first[0].run).stat().st_size
    )
    assert first[2].bytes_written == 0
    counts = weather_archive.archive_counts([*first, *second])
    assert counts["runs_archived"] == 2
    assert counts["runs_skipped"] == 2
    assert counts["runs_unavailable"] == 2
    assert counts["runs_failed"] == 0
    assert counts["nodes_added"] == 12
    assert counts["bytes_written"] == first[0].bytes_written + first[1].bytes_written > 0
    assert counts["failures_by_model"] == {}


def test_i_fallimenti_si_contano_per_modello() -> None:
    outcomes = [
        ra.RunOutcome("ecmwf_ifs025", RUN, "degraded"),
        ra.RunOutcome("ecmwf_ifs025", RUN, "degraded"),
        ra.RunOutcome("icon_d2", RUN, "degraded"),
        ra.RunOutcome("icon_d2", RUN, "archived", 3, 100),
    ]
    counts = weather_archive.archive_counts(outcomes)
    assert counts["runs_failed"] == 3
    assert counts["failures_by_model"] == {"ecmwf_ifs025": 2, "icon_d2": 1}
    assert counts["bytes_written"] == 100


def test_gli_url_delle_corse_passate_sono_impostazioni(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__PREVIOUS_RUNS_URL", "")
    monkeypatch.setenv("OPENMETEO__HISTORICAL_FORECAST_URL", "")
    get_settings.cache_clear()
    assert meteo_client.previous_runs_url() == meteo_client.PREVIOUS_RUNS_URL
    assert meteo_client.historical_forecast_url() == meteo_client.HISTORICAL_FORECAST_URL

    monkeypatch.setenv("OPENMETEO__PREVIOUS_RUNS_URL", "http://altro:8080/v1/forecast")
    monkeypatch.setenv("OPENMETEO__HISTORICAL_FORECAST_URL", "http://altro:8080/v1/storico")
    get_settings.cache_clear()
    assert meteo_client.previous_runs_url() == "http://altro:8080/v1/forecast"
    assert meteo_client.historical_forecast_url() == "http://altro:8080/v1/storico"


def test_la_cartella_di_default_sta_sotto_data_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_DIR", "")
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    get_settings.cache_clear()
    assert ra.archive_root() == tmp_path / "archivio" / "meteo-corse"


async def test_senza_istanza_non_si_ripiega_sull_api_pubblica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    get_settings.cache_clear()
    assert await weather_archive.run() == 2
    monkeypatch.setenv("OPENMETEO__PROFILE", "public")
    get_settings.cache_clear()
    assert await weather_archive.run() == 2


@pytest.mark.parametrize(
    "url",
    ["https://api.open-meteo.com", "https://api.open-meteo.com.", "https://API.open-meteo.com/"],
)
async def test_l_api_pubblica_e_rifiutata_anche_se_chiesta(
    monkeypatch: pytest.MonkeyPatch, url: str
) -> None:
    async def corse(**_: object) -> list[ra.RunOutcome]:
        raise AssertionError("nessuna richiesta all'API pubblica")

    monkeypatch.setattr(ra, "archive_runs", corse)
    assert await weather_archive.run(base_url=url) == 2
    monkeypatch.setenv("OPENMETEO__PROFILE", "autonomous")
    monkeypatch.setenv("OPENMETEO__INSTANCE_URL", url)
    get_settings.cache_clear()
    assert await weather_archive.run() == 2


async def test_l_indirizzo_viene_dal_profilo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    monkeypatch.setenv("OPENMETEO__PROFILE", "autonomous")
    monkeypatch.setenv("OPENMETEO__INSTANCE_URL", "http://istanza:8080")
    get_settings.cache_clear()
    chiesti: list[str] = []

    async def corse(*, url: str, **_: object) -> list[ra.RunOutcome]:
        chiesti.append(url)
        return []

    monkeypatch.setattr(ra, "archive_runs", corse)
    assert await weather_archive.run() == 0
    assert chiesti == ["http://istanza:8080/v1/forecast"]


async def test_retention_zero_tiene_tutto(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_DIR", str(tmp_path))
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS", "0")
    get_settings.cache_clear()
    _write(tmp_path, {(16.75, 41.0): [0.0]})
    assert await weather_archive.run(prune=True) == 0
    assert ra.read_run(tmp_path, "ecmwf_ifs025", RUN) is not None
    assert weather_archive.prune_runs()["status"] == "skipped"


def test_la_potatura_conta_le_corse_per_modello(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_DIR", str(tmp_path))
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS", "1")
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_MODELS", "ecmwf_ifs025,icon_d2")
    get_settings.cache_clear()
    _write(tmp_path, {(16.75, 41.0): [0.0]})
    out = weather_archive.prune_runs()
    assert out == {"runs_pruned": 1, "pruned_by_model": {"ecmwf_ifs025": 1, "icon_d2": 0}}
    assert ra.read_run(tmp_path, "ecmwf_ifs025", RUN) is None
