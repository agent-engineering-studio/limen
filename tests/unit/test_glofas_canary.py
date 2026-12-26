"""Il controllo GloFAS v5 (#978): compatibilità della richiesta e versione dei
dati, separate, per previsione, ri-previsione e storico. Solo fixture: nessuna
chiamata EWDS."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from limen.cli import glofas_canary, glofas_skill
from limen.core import glofas_skill as gs
from limen.core import glofas_v5
from limen.integrations.copernicus import ewds_glofas as eg
from tests.unit.test_glofas_skill import _cfg, _Ewds, _grid, _metrics

nc = pytest.importorskip("netCDF4")
np = pytest.importorskip("numpy")

#: Il giorno dopo il passaggio: la corsa di ieri è il 10/12.
AFTER = datetime(2026, 12, 11, 6, tzinfo=UTC)
MARKERS = {"global:institution": "ECMWF", "dis24:GRIB_dataVersion": "5"}


def _canary_cfg(markers: dict[str, str] | None = None) -> gs.SkillConfig:
    c = _cfg()
    canary = c.canary.model_copy(
        update={
            "cutover": date(2026, 12, 10),
            "version_markers": {"v5": MARKERS if markers is None else markers},
        }
    )
    return c.model_copy(update={"canary": canary})


def _write_v5(
    path: Path,
    request: dict[str, Any],
    *,
    values: Any = None,
    leads: int = 7,
    anticipi: bool = True,
    issued: date | None = None,
    attrs: dict[str, str] | None = None,
) -> None:
    run = issued or date(int(request["year"][0]), int(request["month"][0]), int(request["day"][0]))
    with nc.Dataset(path, "w") as ds:
        _grid(ds)
        for k, v in (attrs if attrs is not None else {"institution": "ECMWF"}).items():
            ds.setncattr(k, v)
        ds.createDimension("forecast_reference_time", 1)
        ds.createDimension("forecast_period", leads)
        t = ds.createVariable("forecast_reference_time", "f8", ("forecast_reference_time",))
        t.units = "days since 2000-01-01"
        t[:] = [(run - date(2000, 1, 1)).days]
        if anticipi:
            p = ds.createVariable("forecast_period", "f8", ("forecast_period",))
            p.units = "hours"
            p[:] = [24.0 * (k + 1) for k in range(leads)]
        v = ds.createVariable(
            "dis24", "f4", ("forecast_reference_time", "forecast_period", "latitude", "longitude")
        )
        v.GRIB_dataVersion = "5"
        data = np.arange(leads, dtype=float) + 10 if values is None else np.asarray(values)
        v[:] = data.reshape(1, leads, 1, 1)


class _V5(_Ewds):
    def __init__(self, **kw: Any) -> None:
        super().__init__()
        self.kw = kw

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
        if name != "cems-glofas-forecast":
            super().retrieve(name, request, target)
            return
        self.calls.append((name, request))
        _write_v5(Path(target), request, **self.kw)


@pytest.fixture
def reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_FORM", "v5")
    monkeypatch.delenv("LIMEN_GLOFAS_CANARY_DATASET", raising=False)
    monkeypatch.setattr(gs, "config", lambda: _canary_cfg())
    return tmp_path


async def test_v5_valida_e_provata(reports: Path) -> None:
    client = _V5()
    assert await glofas_canary.run(AFTER, client=client) == 0
    ((_, request),) = client.calls
    assert request["day"] == ["10"]
    m = _metrics(reports)
    assert m["outcome"] == "GO"
    assert m["v5_proven"] is True
    assert m["request_compatibility"] == "GO"
    assert m["data_version"]["verified"] is True
    assert m["file"]["issued_utc"] == "2026-12-10T00:00:00+00:00"
    assert m["file"]["leads_hours"] == [24.0 * k for k in range(1, 8)]
    assert m["expected"]["issued_utc"] == "2026-12-10T00:00:00+00:00"
    assert m["evidence"]["outcome"] == "GO"
    assert {c["name"] for c in m["evidence"]["criteria"]} >= {"request", "issued", "data_version"}


async def test_v4_di_ieri_non_prova_v5(reports: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_FORM", "v4")
    assert await glofas_canary.run(AFTER, client=_V5()) == 0
    m = _metrics(reports)
    # La richiesta di produzione passa: GO del controllo quotidiano, non di v5.
    assert m["outcome"] == "GO"
    assert m["v5_proven"] is False


async def test_prima_del_passaggio_non_chiede_niente(reports: Path) -> None:
    client = _V5()
    assert await glofas_canary.run(datetime(2026, 12, 9, 6, tzinfo=UTC), client=client) == 0
    assert client.calls == []
    m = _metrics(reports)
    assert m["outcome"] == "INCONCLUSIVE"
    assert m["stage"] == "plan"
    assert m["request_compatibility"] is None


async def test_versione_non_accertata_senza_segni(
    reports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gs, "config", lambda: _canary_cfg(markers={}))
    assert await glofas_canary.run(AFTER, client=_V5()) == 0
    m = _metrics(reports)
    assert m["outcome"] == "INCONCLUSIVE"
    assert m["request_compatibility"] == "GO"
    assert "nessun segno configurato" in " ".join(m["evidence"]["reasons"])


async def test_segni_assenti_nel_file(reports: Path) -> None:
    assert await glofas_canary.run(AFTER, client=_V5(attrs={})) == 0
    m = _metrics(reports)
    assert m["outcome"] == "INCONCLUSIVE"
    assert m["data_version"]["verified"] is False


@pytest.mark.parametrize(
    ("kw", "outcome"),
    [
        ({"values": [np.nan] * 7}, "INCONCLUSIVE"),
        ({"values": [0.0] * 7}, "INCONCLUSIVE"),
        ({"leads": 5, "values": list(range(5))}, "NO-GO"),
        ({"values": [1, 2, np.nan, 4, 5, 6, 7]}, "NO-GO"),
        ({"issued": date(2026, 12, 8)}, "INCONCLUSIVE"),
    ],
    ids=["tutti-nan", "picco-nullo", "anticipo-mancante", "nan-a-un-anticipo", "corsa-vecchia"],
)
async def test_cosa_non_prova_v5(reports: Path, kw: dict[str, Any], outcome: str) -> None:
    assert await glofas_canary.run(AFTER, client=_V5(**kw)) == 0
    m = _metrics(reports)
    assert m["outcome"] == outcome
    assert m["v5_proven"] is False


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        ("Maximum number of queued requests reached", "INCONCLUSIVE"),
        ("No data available for the requested date", "INCONCLUSIVE"),
        ("invalid request: timespan not allowed", "NO-GO"),
    ],
)
async def test_errori_della_richiesta(reports: Path, error: str, outcome: str) -> None:
    client = _Ewds(fail_on=1, error=error)
    assert await glofas_canary.run(AFTER, client=client) == 0
    m = _metrics(reports)
    assert m["outcome"] == outcome
    assert len(client.calls) == 1  # nessun nuovo tentativo sulla coda condivisa
    assert (m["retry"] is not None) == (outcome == "INCONCLUSIVE")


# --- ri-previsione v5 (#1044) -------------------------------------------------

V5 = datetime(2026, 12, 20, 6, tzinfo=UTC)


def _vincoli(days: tuple[str, ...], **altro: Any) -> Any:
    """Il catalogo EWDS finto: a un mese che non ha, risponde con la versione vuota."""

    async def vincoli(url: str, scelti: dict[str, list[str]]) -> dict[str, Any]:
        assert scelti["system_version"] == ["version_5_0"]
        offerto = (scelti["year"], scelti["month"]) == (["2026"], ["12"])
        c = {
            "system_version": ["version_5_0"] if offerto else [],
            "product_type": ["control_reforecast", "ensemble_perturbed_reforecast"],
            "variable": ["average_river_discharge_in_the_last_24_hours"],
            "timespan": ["time_mean"],
            "data_format": ["grib", "netcdf"],
            "download_format": ["unarchived", "zip"],
            "day": list(days),
            "hyear": ["2024", "2025"],
            "hmonth": scelti["month"],
            "hday": scelti.get("day", list(days)),
        }
        return c | altro

    return vincoli


class _Rifatte(_Ewds):
    """Il reforecast v5: la data storica della richiesta è l'emissione nel file."""

    def __init__(self, *, rotto: bool = False, **kw: Any) -> None:
        super().__init__(**{k: kw.pop(k) for k in ("fail_on", "error") if k in kw})
        self.rotto = rotto
        self.kw = kw

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
        if self.fail_on is not None:
            super().retrieve(name, request, target)
        self.calls.append((name, request))
        if self.rotto:
            Path(target).write_text("<html>servizio sospeso</html>")
            return
        storica = date(*(int(request[k][0]) for k in ("hyear", "hmonth", "hday")))
        _write_v5(Path(target), request, **{"issued": storica, **self.kw})


@pytest.fixture
def ri_previsione(reports: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "reforecast")
    monkeypatch.setenv("GLOFAS_EWDS_DATA_DIR", str(reports / "data"))
    monkeypatch.setattr(eg, "vincoli_ri_previsione", _vincoli(("01", "05", "09", "13", "17")))
    c = _canary_cfg()
    segni = {"v5": {}, "v5-reforecast": MARKERS}
    canary = c.canary.model_copy(update={"version_markers": segni})
    cfg = c.model_copy(update={"canary": canary})
    monkeypatch.setattr(gs, "config", lambda: cfg)
    return reports


async def _skill(reports: Path, now: datetime) -> dict[str, Any]:
    for f in (reports / "reports").glob("*"):
        f.unlink()
    client = _Ewds()
    assert await glofas_skill.run(now, client=client) == 0
    assert client.calls == []
    m = _metrics(reports)
    assert m["requests"] == 0 and m["fetched"] == []
    return m


async def test_ri_previsione_v5_go_autorizza_ma_senza_soglie_non_scarica(
    ri_previsione: Path,
) -> None:
    client = _Rifatte()
    assert await glofas_canary.run(V5, client=client) == 0
    ((name, r),) = client.calls
    assert name == "cems-glofas-reforecast"
    # L'ultima corsa operativa offerta, con l'anno storico più recente.
    assert (r["year"], r["month"], r["day"]) == (["2026"], ["12"], ["17"])
    assert (r["hyear"], r["hmonth"], r["hday"]) == (["2025"], ["12"], ["17"])
    assert (r["system_version"], r["data_format"]) == (["version_5_0"], "netcdf")
    m = _metrics(ri_previsione)
    assert (m["outcome"], m["v5_proven"]) == ("GO", True)
    assert (m["reference_cycle"], m["hindcast"]) == ("2026-12-17", "2025-12-17")
    assert len(m["file_sha256"]) == 64 and set(m["file"]["grid"]) == {"latitude", "longitude"}
    s = await _skill(ri_previsione, V5)
    assert (s["stopped"], s["v5_proof_valid"]) == ("reforecast_v5_no_thresholds", True)


@pytest.mark.parametrize("days", [("01", "05", "09"), ("25",), ()])
async def test_ri_previsione_v5_senza_corsa_operativa_non_chiede(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch, days: tuple[str, ...]
) -> None:
    """Pre-rilascio, futura o assente: nessun ripiego su un'altra data."""
    monkeypatch.setattr(eg, "vincoli_ri_previsione", _vincoli(days))
    client = _Rifatte()
    assert await glofas_canary.run(V5, client=client) == 0
    assert client.calls == []
    m = _metrics(ri_previsione)
    assert (m["outcome"], m["reference_cycle"]) == ("INCONCLUSIVE", None)
    assert (await _skill(ri_previsione, V5))["stopped"] == "reforecast_v5_unverified"


@pytest.mark.parametrize(
    "altro",
    [
        {"system_version": []},
        {"data_format": ["grib"]},
        {"variable": ["soil_wetness_index"]},
        {"hday": ["13", "17"]},
    ],
)
async def test_un_catalogo_che_non_offre_il_prodotto(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch, altro: dict[str, Any]
) -> None:
    monkeypatch.setattr(eg, "vincoli_ri_previsione", _vincoli(("13",), **altro))
    client = _Rifatte()
    assert await glofas_canary.run(V5, client=client) == 0
    assert client.calls == []
    assert _metrics(ri_previsione)["outcome"] == "INCONCLUSIVE"


@pytest.mark.parametrize("risposta", [None, 500, [], {"day": [None]}])
async def test_un_catalogo_che_non_risponde(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch, risposta: Any
) -> None:
    async def giu(metodo: str, url: str, **kw: Any) -> httpx.Response:
        if risposta is None:
            raise httpx.ConnectError("giù")
        if isinstance(risposta, dict):
            risposta["system_version"] = ["version_5_0"]
        codice, corpo = (risposta, {}) if isinstance(risposta, int) else (200, risposta)
        return httpx.Response(codice, json=corpo, request=httpx.Request(metodo, url))

    monkeypatch.undo()
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(ri_previsione / "reports"))
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_FORM", "v5")
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "reforecast")
    monkeypatch.setattr(eg, "fetch_with_retry", giu)
    assert await glofas_canary.run(V5, client=_Rifatte()) == 0
    assert _metrics(ri_previsione)["outcome"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    ("kw", "outcome"),
    [
        ({"attrs": {}}, "INCONCLUSIVE"),  # versione mancante
        ({"attrs": {"institution": "altro"}}, "NO-GO"),  # il file dice un altro prodotto
        ({"anticipi": False}, "INCONCLUSIVE"),
        ({"issued": date(2024, 12, 17)}, "INCONCLUSIVE"),  # altra data storica
        ({"leads": 5}, "NO-GO"),
        ({"values": [1, 2, 3, float("nan"), 5, 6, 7]}, "NO-GO"),
        ({"rotto": True}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "Maximum number of queued requests"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "No data available"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "MARS returned no data"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "403 required licences not accepted"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "500 Server Error"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "Download failed: downloaded 3 of 9"}, "INCONCLUSIVE"),
        ({"fail_on": 1, "error": "invalid request: variable"}, "NO-GO"),
    ],
)
async def test_cosa_non_autorizza_la_skill(
    ri_previsione: Path, kw: dict[str, Any], outcome: str
) -> None:
    assert await glofas_canary.run(V5, client=_Rifatte(**kw)) == 0
    assert _metrics(ri_previsione)["outcome"] == outcome
    s = await _skill(ri_previsione, V5)
    assert (s["stopped"], s["v5_proof_valid"]) == ("reforecast_v5_unverified", False)


async def test_lo_stesso_file_si_rilegge_senza_una_nuova_richiesta(ri_previsione: Path) -> None:
    assert await glofas_canary.run(V5, client=_Rifatte()) == 0
    secondo = _Rifatte()
    # Rileggere non rinnova la prova: dopo un mese è scaduta lo stesso.
    dopo = V5 + timedelta(days=31)
    assert await glofas_canary.run(dopo, client=secondo) == 0
    assert secondo.calls == []
    assert (await _skill(ri_previsione, dopo))["v5_proof_valid"] is False
    # Un file che non è un NetCDF non resta: la volta dopo si richiede.
    cartella = glofas_canary.reforecast_v5_folder()
    for f in cartella.glob("*.nc"):
        f.unlink()
    assert await glofas_canary.run(V5, client=_Rifatte(rotto=True)) == 0
    assert list(cartella.glob("*.nc")) == []
    terzo = _Rifatte()
    assert await glofas_canary.run(V5, client=terzo) == 0
    assert len(terzo.calls) == 1


async def test_una_coda_piena_non_cancella_la_prova_buona(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await glofas_canary.run(V5, client=_Rifatte()) == 0
    monkeypatch.setattr(eg, "vincoli_ri_previsione", _vincoli(("13", "17", "21")))
    dopo = V5 + timedelta(days=2)
    piena = _Rifatte(fail_on=1, error="Maximum number of queued requests")
    assert await glofas_canary.run(dopo, client=piena) == 0
    assert (await _skill(ri_previsione, dopo))["v5_proof_valid"] is True


@pytest.mark.parametrize(
    "kw",
    [{"leads": 5}, {"attrs": {}}, {"rotto": True}, {"issued": date(2024, 12, 21)}],
)
async def test_un_file_che_la_contraddice_sostituisce_la_prova(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch, kw: dict[str, Any]
) -> None:
    assert await glofas_canary.run(V5, client=_Rifatte()) == 0
    monkeypatch.setattr(eg, "vincoli_ri_previsione", _vincoli(("13", "17", "21")))
    dopo = V5 + timedelta(days=2)
    assert await glofas_canary.run(dopo, client=_Rifatte(**kw)) == 0
    assert (await _skill(ri_previsione, dopo))["v5_proof_valid"] is False


async def test_a_gennaio_vale_la_corsa_di_dicembre(ri_previsione: Path) -> None:
    client = _Rifatte()
    assert await glofas_canary.run(datetime(2027, 1, 2, 6, tzinfo=UTC), client=client) == 0
    ((_, r),) = client.calls
    assert (r["year"], r["month"], r["day"]) == (["2026"], ["12"], ["17"])


async def test_il_go_della_previsione_non_sblocca_la_skill(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "forecast")
    monkeypatch.setattr(gs, "config", lambda: _canary_cfg())
    assert await glofas_canary.run(V5, client=_V5()) == 0
    assert _metrics(ri_previsione)["outcome"] == "GO"
    assert (await _skill(ri_previsione, V5))["v5_proof_valid"] is False


async def test_la_prova_scade_e_vale_per_una_configurazione(
    ri_previsione: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert await glofas_canary.run(V5, client=_Rifatte()) == 0
    assert (await _skill(ri_previsione, V5 + timedelta(days=30)))["v5_proof_valid"] is True
    assert (await _skill(ri_previsione, V5 + timedelta(days=31)))["v5_proof_valid"] is False
    cfg = gs.config()
    altra = cfg.canary.model_copy(update={"area": (46.0, 11.5, 44.75, 11.75)})
    monkeypatch.setattr(gs, "config", lambda: cfg.model_copy(update={"canary": altra}))
    assert (await _skill(ri_previsione, V5))["v5_proof_valid"] is False


def test_si_cercano_i_mesi_dal_primo_ciclo() -> None:
    assert glofas_v5.months_to_search(date(2026, 12, 12)) == [(2026, 12)]
    assert glofas_v5.months_to_search(date(2027, 2, 3)) == [(2027, 2), (2027, 1), (2026, 12)]
    assert glofas_v5.months_to_search(date(2026, 11, 30)) == []


async def test_skill_v4_non_riparte_dopo_cutover(
    reports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GLOFAS_EWDS_DATA_DIR", str(reports / "data"))
    legacy = glofas_skill.data_folder("version_4_0")
    legacy.mkdir(parents=True)
    (legacy / "legacy.json").write_text("{}", encoding="utf-8")
    client = _Ewds()
    assert await glofas_skill.run(datetime(2026, 12, 18, 6, tzinfo=UTC), client=client) == 0
    m = _metrics(reports)
    assert client.calls == []
    assert m["stopped"] == "reforecast_v5_unverified"
    assert m["requests"] == 0
    assert m["fetched"] == []
    assert m["glofas_version"] == "version_5_0"
    assert (legacy / "legacy.json").read_text(encoding="utf-8") == "{}"


async def test_storico_a_parte(reports: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "historical")
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_FORM", "v4")
    client = _Ewds()
    assert await glofas_canary.run(AFTER, client=client) == 0
    ((name, request),) = client.calls
    assert name == "cems-glofas-historical"
    assert request["product_type"] == ["intermediate"]
    assert request["day"] == ["06"]
    m = _metrics(reports)
    assert m["outcome"] == "GO"
    assert m["expected"]["leads_hours"] == []


async def test_dataset_sconosciuto(reports: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "altro")
    assert await glofas_canary.run(AFTER, client=_Ewds()) == 2


def test_versione_accertata_solo_con_tutti_i_segni() -> None:
    fatti = eg.FattiFile((), None, (), {"global:institution": "ECMWF"})
    assert not eg.versione_accertata(fatti, {})
    assert eg.versione_accertata(fatti, {"global:institution": "ecmwf"})
    assert not eg.versione_accertata(fatti, {"global:institution": "ECMWF", "x:y": "5"})


# --- frammenti della skill: una cartella e una provenienza per versione ---------


def test_frammenti_isolati_per_versione(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GLOFAS_EWDS_DATA_DIR", str(tmp_path))
    root = glofas_skill.data_folder(glofas_skill.LEGACY_VERSION)
    assert root == tmp_path / glofas_skill.SUBFOLDER
    assert glofas_skill.data_folder("version_5_0") == root / "version_5_0"


def test_provenienza_dei_frammenti() -> None:
    v4 = glofas_skill.shard_provenance(eg.FORME["v5"], AFTER)
    # La forma v5 è della previsione: non si applica ai dataset della skill.
    assert not any(d["form_applied"] for d in v4["datasets"].values())
    legacy = glofas_skill.provenance_summary({"a", "b"}, {"a": v4})
    assert legacy["versions"] == ["version_4_0"]
    assert (legacy["with_provenance"], legacy["without_provenance"]) == (1, 1)
    assert legacy["mixed"] is False
    v5 = {
        **v4,
        "datasets": {k: {**d, "system_version": "version_5_0"} for k, d in v4["datasets"].items()},
    }
    misti = glofas_skill.provenance_summary({"a", "b"}, {"a": v4, "b": v5})
    assert misti["mixed"] is True
    assert misti["versions"] == ["version_4_0", "version_5_0"]
