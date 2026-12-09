"""La skill GloFAS per anticipo e il controllo della forma EWDS (#808).

Nessuna rete: un client EWDS finto scrive NetCDF minimi (una cella) con la
forma dei file veri (``dis24`` con ``number``, ``forecast_reference_time``,
``forecast_period``; ``avg_dis`` con ``valid_time`` a fine giornata).
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from limen.cli import glofas_canary, glofas_skill
from limen.core import glofas_skill as gs
from limen.integrations.copernicus import ewds_glofas as eg

nc = pytest.importorskip("netCDF4")
np = pytest.importorskip("numpy")

CELL = (11.625, 44.875)
NODE = (11.575, 44.875)
THRESHOLD = 100.0
NOW = datetime(2026, 12, 9, 6, tzinfo=UTC)


def _cfg(years: tuple[int, int] = (2010, 2010), months_per_run: int = 2) -> gs.SkillConfig:
    return gs.SkillConfig.model_validate(
        {
            "version": "test",
            "warn_at": 0.5,
            "bins": 10,
            "years": list(years),
            "months_per_run": months_per_run,
            "canary": {"area": [45.0, 11.5, 44.75, 11.75], "node": list(NODE)},
            "floods": [
                {
                    "id": "po-test",
                    "kind": "long",
                    "start": "2010-03-10",
                    "end": "2010-03-12",
                    "river_cell": list(CELL),
                    "thresholds_m3s": {"2": THRESHOLD, "5": 200.0, "20": 300.0},
                }
            ],
        }
    )


def _discharge(day: date) -> float:
    # Sopra la soglia dal 10 al 12 marzo, sotto il resto dell'anno.
    return 150.0 if date(2010, 3, 10) <= day <= date(2010, 3, 12) else 50.0


def _grid(ds: Any) -> None:
    ds.createDimension("latitude", 1)
    ds.createDimension("longitude", 1)
    ds.createVariable("latitude", "f8", ("latitude",))[:] = [CELL[1]]
    ds.createVariable("longitude", "f8", ("longitude",))[:] = [CELL[0]]


def _write_reforecast(path: Path, request: dict[str, Any]) -> None:
    year, month = int(request["hyear"][0]), int(request["hmonth"][0])
    runs = [date(year, month, int(d)) for d in request["hday"]]
    members = 1 if request["product_type"][0].startswith("control") else 10
    leads = len(request["leadtime_hour"])
    with nc.Dataset(path, "w") as ds:
        _grid(ds)
        ds.createDimension("number", members)
        ds.createDimension("forecast_reference_time", len(runs))
        ds.createDimension("forecast_period", leads)
        t = ds.createVariable("forecast_reference_time", "f8", ("forecast_reference_time",))
        t.units = "days since 2000-01-01"
        t[:] = [(r - date(2000, 1, 1)).days for r in runs]
        v = ds.createVariable(
            "dis24",
            "f4",
            ("number", "forecast_reference_time", "forecast_period", "latitude", "longitude"),
        )
        data = np.zeros((members, len(runs), leads, 1, 1))
        for i, r in enumerate(runs):
            for k in range(leads):
                # Ogni membro vede la piena del giorno che prevede: probabilità 1.
                data[:, i, k] = _discharge(r + timedelta(days=k))
        v[:] = data


def _write_history(path: Path, request: dict[str, Any]) -> None:
    year, month = int(request["year"][0]), int(request["month"][0])
    days = [date(year, month, int(d)) for d in request["day"]]
    with nc.Dataset(path, "w") as ds:
        _grid(ds)
        ds.createDimension("valid_time", len(days))
        t = ds.createVariable("valid_time", "f8", ("valid_time",))
        t.units = "days since 2000-01-01"
        t[:] = [(d - date(2000, 1, 1)).days + 1 for d in days]  # fine del giorno
        v = ds.createVariable("avg_dis", "f4", ("valid_time", "latitude", "longitude"))
        v[:] = np.array([_discharge(d) for d in days]).reshape(-1, 1, 1)


def _write_forecast(path: Path, variable: str = "dis24") -> None:
    with nc.Dataset(path, "w") as ds:
        _grid(ds)
        ds.createDimension("forecast_period", 7)
        ds.createVariable(variable, "f4", ("forecast_period", "latitude", "longitude"))[:] = (
            np.arange(7, dtype=float).reshape(7, 1, 1) + 10
        )


class _Ewds:
    """Il client EWDS finto: registra le richieste, una alla volta, e scrive i file."""

    def __init__(self, fail_on: int | None = None, error: str = "") -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail_on = fail_on
        self.error = error
        self.active = 0

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
        assert self.active == 0, "due richieste EWDS insieme"
        self.active += 1
        try:
            self.calls.append((name, request))
            if self.fail_on is not None and len(self.calls) == self.fail_on:
                raise RuntimeError(self.error)
            if name == "cems-glofas-reforecast":
                _write_reforecast(Path(target), request)
            elif name == "cems-glofas-historical":
                _write_history(Path(target), request)
            else:
                _write_forecast(Path(target))
        finally:
            self.active -= 1


@pytest.fixture
def ambiente(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "data"
    monkeypatch.setenv("GLOFAS_EWDS_DATA_DIR", str(data))
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path / "reports"))
    for name in (
        "LIMEN_GLOFAS_SKILL_YEARS",
        "LIMEN_GLOFAS_SKILL_MONTHS",
        "LIMEN_GLOFAS_SKILL_FORM",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(gs, "config", lambda: _cfg())
    # I giorni delle ri-previsioni, come li dicono i vincoli EWDS: lunedì e giovedì.
    folder = data / glofas_skill.SUBFOLDER
    folder.mkdir(parents=True)
    offered = {
        f"{m:02d}": ["01", "04", "08", "11", "15", "18", "22", "25", "29"] for m in range(1, 13)
    }
    (folder / glofas_skill.OFFERED).write_text(json.dumps(offered))
    return tmp_path


def _metrics(root: Path) -> dict[str, Any]:
    (path,) = sorted((root / "reports").glob("*.metriche.json"))
    out: dict[str, Any] = json.loads(path.read_text())
    path.unlink()
    for other in (root / "reports").glob("*"):
        other.unlink()
    return out


# --- il piano ---------------------------------------------------------------------


def test_il_piano_mette_prima_i_mesi_delle_piene() -> None:
    planned = gs.plan((2010, 2010), _cfg().floods)
    assert len(planned) == 12
    # La piena del 10 marzo: le corse con anticipo di sette giorni partono il 3.
    assert [s.name for s in planned[:1]] == ["2010-03"]
    assert {s.name for s in planned} == {f"2010-{m:02d}" for m in range(1, 13)}


def test_i_frammenti_falliti_vanno_in_fondo() -> None:
    planned = gs.plan((2010, 2010), _cfg().floods)
    order = gs.todo(planned, {"2010-01"}, {"2010-03": 1})
    assert order[-1].name == "2010-03"
    assert "2010-01" not in {s.name for s in order}


def test_anni_fuori_dalle_ri_previsioni() -> None:
    assert gs.parse_years("", (2003, 2023)) == (2003, 2023)
    assert gs.parse_years("2014", (2003, 2023)) == (2014, 2014)
    with pytest.raises(ValueError, match="2003-2023"):
        gs.parse_years("2024", (2003, 2023))


def test_niente_29_febbraio_2003() -> None:
    assert gs.run_days(2003, 2, ["01", "29"]) == ["01"]
    assert gs.run_days(2004, 2, ["01", "29"]) == ["01", "29"]


def test_la_configurazione_vera_si_carica() -> None:
    gs.config.cache_clear()
    cfg = gs.config()
    assert cfg.years == (2003, 2023)
    assert len(gs.cells(cfg.floods)) == 32
    assert len(gs.plan(cfg.years, cfg.floods)) == 252


# --- la corsa ---------------------------------------------------------------------


async def test_una_corsa_scarica_pochi_mesi_e_riprende(ambiente: Path) -> None:
    client = _Ewds()
    assert await glofas_skill.run(NOW, client=client) == 0
    # Due mesi, tre richieste ciascuno, una alla volta: controllo, membri, rianalisi.
    assert [n for n, _ in client.calls] == [
        "cems-glofas-reforecast",
        "cems-glofas-reforecast",
        "cems-glofas-historical",
    ] * 2
    m = _metrics(ambiente)
    assert m["outcome"] == "inconclusive"
    assert m["progress"] == {
        "done": 2,
        "total": 12,
        "first_year": 2010,
        "last_year": 2010,
        "months_per_run": 2,
    }
    assert m["fetched"] == ["2010-03", "2010-01"]
    folder = ambiente / "data" / glofas_skill.SUBFOLDER
    assert not list((folder / "files").glob("*.nc")), "i NetCDF si cancellano"

    again = _Ewds()
    assert await glofas_skill.run(NOW, client=again) == 0
    assert {r["hmonth"][0] for n, r in again.calls if "hmonth" in r} == {"02", "04"}
    assert _metrics(ambiente)["progress"]["done"] == 4


async def test_coda_piena_si_ferma_senza_ritentare(ambiente: Path) -> None:
    client = _Ewds(fail_on=1, error="400 Client Error: Maximum number of queued requests reached")
    assert await glofas_skill.run(NOW, client=client) == 0
    assert len(client.calls) == 1
    m = _metrics(ambiente)
    assert m["stopped"] == "queue_full"
    assert m["failures"] == {}
    assert m["outcome"] == "inconclusive"
    report_text = gs.report_markdown(m)
    assert "Coda EWDS piena, riprovo" in report_text


async def test_un_frammento_fallito_si_riprova_dopo_gli_altri(ambiente: Path) -> None:
    client = _Ewds(fail_on=2, error="licence not accepted")
    assert await glofas_skill.run(NOW, client=client) == 1
    folder = ambiente / "data" / glofas_skill.SUBFOLDER
    failures = json.loads((folder / glofas_skill.FAILURES).read_text())
    assert failures == {"2010-03": 1}
    # Niente frammento a metà, niente file lasciati.
    assert not (folder / "2010-03.json").exists()
    assert not list((folder / "files").glob("*"))

    again = _Ewds()
    assert await glofas_skill.run(NOW, client=again) == 0
    assert again.calls[0][1]["hmonth"] != ["03"]
    assert _metrics(ambiente)["failures"] == {"2010-03": 1}


async def test_completa_la_tabella_per_anticipo(
    ambiente: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_SKILL_MONTHS", "12")
    assert await glofas_skill.run(NOW, client=_Ewds()) == 0
    m = _metrics(ambiente)
    assert m["outcome"] == "complete"
    assert m["form"] == "v4"
    assert m["glofas_version"] == "version_4_0"
    r = m["results"]
    assert r["cells"] == 1
    # Una previsione perfetta: tutto colto, nessun falso allarme, Brier 0.
    lead1 = r["by_size"]["medium"]["1"]
    assert lead1["events"] == 1  # la corsa dell'11 marzo, il giorno stesso
    assert lead1["hit_rate"] == 1.0
    assert lead1["false_alarm_ratio"] == 0.0
    assert lead1["brier"] == 0.0
    assert r["floods_warned"]["long"]["1"] == [1, 1]
    assert "Avanzamento" in gs.report_markdown(m)

    # A frammenti completi una corsa non chiede più niente all'EWDS.
    idle = _Ewds()
    assert await glofas_skill.run(NOW, client=idle) == 0
    assert idle.calls == []


def test_punteggio_su_un_frammento_sintetico() -> None:
    found = gs.cells(_cfg().floods)
    key = gs.cell_key(CELL)
    run = date(2010, 3, 8)
    # Metà dei membri sopra la soglia il giorno 3 (10 marzo), che è sopra.
    members = np.full((10, 3), 50.0)
    members[:5, 2] = 150.0
    data = gs.shard(
        found,
        {key: {run: members}},
        {key: {run + timedelta(days=k): _discharge(run + timedelta(days=k)) for k in range(3)}},
    )
    assert data[key]["runs"]["2010-03-08"]["2"] == [0.0, 0.0, 0.5]
    pairs = gs.scored(found, data)
    assert pairs["all"] == [(1, 0.0, False), (2, 0.0, False), (3, 0.5, True)]


# --- la forma delle richieste -------------------------------------------------------


def test_la_forma_v4_lascia_la_richiesta_com_e() -> None:
    request = {"variable": ["river_discharge_in_the_last_24_hours"]}
    assert eg.FORME["v4"].adatta("cems-glofas-forecast", request) == request
    client = _Ewds()
    assert eg.con_forma(client, eg.FORME["v4"]) is client


def test_la_forma_v5_rinomina_solo_la_previsione() -> None:
    request = {"variable": ["river_discharge_in_the_last_24_hours"]}
    v5 = eg.FORME["v5"]
    assert v5.adatta("cems-glofas-forecast", request) == {
        "variable": ["average_river_discharge_in_the_last_24_hours"],
        "timespan": ["time_mean"],
    }
    assert v5.adatta("cems-glofas-reforecast", request) == request


@pytest.mark.parametrize(
    ("text", "full", "transient"),
    [
        ("Maximum number of queued requests reached", True, True),
        ("429 Too Many Requests", True, True),
        ("503 Service Unavailable", False, True),
        ("Read timed out", False, True),
        ("invalid value for variable: river_discharge_in_the_last_24_hours", False, False),
    ],
)
def test_errori_ewds(text: str, full: bool, transient: bool) -> None:
    assert eg.coda_piena(RuntimeError(text)) is full
    assert eg.transitorio(RuntimeError(text)) is transient


# --- il controllo di compatibilità --------------------------------------------------


@pytest.fixture
def reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.delenv("LIMEN_GLOFAS_CANARY_FORM", raising=False)
    monkeypatch.setattr(gs, "config", lambda: _cfg())
    return tmp_path


async def test_canary_go(reports: Path) -> None:
    client = _Ewds()
    assert await glofas_canary.run(NOW, client=client) == 0
    ((name, request),) = client.calls
    assert name == "cems-glofas-forecast"
    assert request["product_type"] == ["control_forecast"]
    assert request["day"] == ["08"]
    assert request["area"] == [45.0, 11.5, 44.75, 11.75]
    m = _metrics(reports)
    assert m["outcome"] == "GO"
    # Il decisore AI legge l'esito sotto `gate`.
    from limen.core.lab_review import declares_gate

    assert m["gate"] == {"outcome": "GO"} and declares_gate(m)
    assert m["members_leads"] == [1, 7]
    assert m["peak_m3s"] == 16.0


async def test_canary_no_go_con_il_testo_ewds(reports: Path) -> None:
    client = _Ewds(fail_on=1, error="invalid request: variable not in allowed values")
    assert await glofas_canary.run(NOW, client=client) == 0
    m = _metrics(reports)
    assert m["outcome"] == "NO-GO"
    assert "variable not in allowed values" in m["error"]


async def test_canary_no_go_se_il_file_cambia(reports: Path) -> None:
    class _Renamed(_Ewds):
        def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
            self.calls.append((name, request))
            _write_forecast(Path(target), "avg_dis24")

    assert await glofas_canary.run(NOW, client=_Renamed()) == 0
    m = _metrics(reports)
    assert m["outcome"] == "NO-GO"
    assert m["stage"] == "read"
    assert "dis24" in m["error"]


async def test_canary_coda_piena_non_dice_niente(reports: Path) -> None:
    client = _Ewds(fail_on=1, error="Maximum number of queued requests reached")
    assert await glofas_canary.run(NOW, client=client) == 0
    assert _metrics(reports)["outcome"] == "INCONCLUSIVE"


async def test_canary_prova_la_forma_v5(reports: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_FORM", "v5")
    client = _Ewds()
    assert await glofas_canary.run(NOW, client=client) == 0
    assert client.calls[0][1]["variable"] == ["average_river_discharge_in_the_last_24_hours"]
    assert _metrics(reports)["form"] == "v5"
