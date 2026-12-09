"""Il controllo GloFAS v5 (#978): compatibilità della richiesta e versione dei
dati, separate, per previsione, ri-previsione e storico. Solo fixture: nessuna
chiamata EWDS."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from limen.cli import glofas_canary, glofas_skill
from limen.core import glofas_skill as gs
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


async def test_ri_previsione_a_parte_senza_la_forma_della_previsione(
    reports: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "reforecast")

    async def offerti(url: str, mese: int) -> list[str]:
        return ["15", "04"]

    monkeypatch.setattr(eg, "giorni_offerti", offerti)
    client = _Ewds()
    assert await glofas_canary.run(AFTER, client=client) == 0
    ((name, request),) = client.calls
    assert name == "cems-glofas-reforecast"
    assert request["hday"] == ["04"] and request["hyear"] == ["2023"]
    # La forma v5 non tocca la ri-previsione.
    assert request["variable"] == ["river_discharge_in_the_last_24_hours"]
    assert "timespan" not in request
    m = _metrics(reports)
    assert m["dataset_kind"] == "reforecast"
    assert m["request_compatibility"] == "GO"
    # Versione v5 non accertata sulla ri-previsione v4: niente v5.
    assert m["outcome"] == "INCONCLUSIVE"
    assert m["v5_proven"] is False


async def test_ri_previsione_incompatibile(reports: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_GLOFAS_CANARY_DATASET", "reforecast")

    async def offerti(url: str, mese: int) -> list[str]:
        return ["04"]

    monkeypatch.setattr(eg, "giorni_offerti", offerti)

    class _Rotta(_Ewds):
        def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
            self.calls.append((name, request))
            with nc.Dataset(target, "w") as ds:
                _grid(ds)
                ds.createDimension("x", 3)
                ds.createVariable("dis24", "f4", ("x",))[:] = [1, 2, 3]

    assert await glofas_canary.run(AFTER, client=_Rotta()) == 0
    m = _metrics(reports)
    assert m["outcome"] == "NO-GO"
    assert m["stage"] == "read"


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
