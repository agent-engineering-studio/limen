"""Il confronto HRL (#1060) su raster sintetici: medie, ignoto, comuni e ISPRA."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

from limen.cli import hrl_compare
from limen.integrations.imperviousness import compare

X, Y = 4_200_000, 2_500_000


def _write(folder: Path, product_id: str, values: Any, res: int) -> None:
    target = folder / product_id
    target.mkdir(parents=True)
    a = np.asarray(values, dtype="uint8")
    with rasterio.open(
        target / f"{product_id}.tif",
        "w",
        driver="GTiff",
        width=a.shape[1],
        height=a.shape[0],
        count=1,
        dtype="uint8",
        crs="EPSG:3035",
        transform=from_origin(X, Y, res, res),
    ) as dst:
        dst.write(a, 1)
    _manifest(target, "2026-12-26")


def _manifest(target: Path, day: str) -> None:
    (tif,) = target.glob("*.tif")
    files = {tif.name: hashlib.sha256(tif.read_bytes()).hexdigest()}
    doc = {"retrieved_at": f"{day}T09:00:00+00:00", "files": files}
    (target / "manifest.json").write_text(json.dumps(doc))


def test_media_dei_blocchi_ignoto_e_copertura() -> None:
    v = np.array([[0.0, 100.0], [np.nan, 50.0]])
    assert compare.block_mean(v, 2, 0.75)[0, 0] == 50.0
    assert np.isnan(compare.block_mean(v, 2, 0.8)[0, 0])
    assert compare.block_mean(np.zeros((2, 2)), 2, 0.8)[0, 0] == 0.0
    with pytest.raises(ValueError, match="blocchi"):
        compare.block_mean(np.zeros((3, 2)), 2, 0.8)
    assert compare.agreement(np.array([[np.nan]]), np.array([[1.0]]))["mean_a"] is None


def test_i_comuni_a_meta_o_con_ignoti_restano_fuori() -> None:
    v = np.full((10, 10), 40.0)
    v[9, 9] = np.nan
    t = from_origin(X, Y, 100, 100)
    extent = box(X, Y - 1000, X + 1000, Y)
    areas = {
        "dentro": box(X + 100, Y - 500, X + 500, Y - 100),
        "a_meta": box(X + 500, Y - 500, X + 1500, Y - 100),
        "con_ignoto": box(X + 500, Y - 990, X + 990, Y - 600),
    }
    assert compare.area_means(v, t, extent, areas) == {"dentro": 40.0}


def test_correlazione_solo_con_abbastanza_comuni() -> None:
    assert compare.rank_correlation([1.0, 2.0], [1.0, 2.0]) is None
    a = [float(i) for i in range(12)]
    assert compare.rank_correlation(a, [2 * x for x in a]) == 1.0


def test_quota_ispra_dagli_ettari() -> None:
    row = {"pct_2025": 50.0, "ha_2025": 100.0, "ha_2021": 90.0, "ha_2024": 98.0}
    assert hrl_compare.ispra_share(row, 2024) == pytest.approx(49.0)


async def test_report_e_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.delenv(hrl_compare.ISPRA_ENV, raising=False)
    monkeypatch.setattr(hrl_compare, "TILES", {"prova": "E42N24"})
    folder = tmp_path / "research" / "hrl"
    # 201 è «invariato non sigillato», cioè zero; 99 è un punto in meno.
    values = {"imd_2021": 10, "imd_2024": 9, "imdc": 201, "imdcs": 99}
    for key, (name, *_rest) in hrl_compare.PRODUCTS.items():
        a = np.full((20, 20), values[key])
        a[:10, :10] = 255
        _write(folder, name.format("E42N24"), a, 100)
    _write(folder, hrl_compare.FINE.format("E42N24"), np.full((200, 200), 13), 10)
    _write(folder, hrl_compare.CONFIDENCE.format("E42N24"), np.full((200, 200), 60), 10)
    assert await hrl_compare.run() == 0
    (report,) = (tmp_path / "reports").glob("*.metriche.json")
    t = json.loads(report.read_text())["tiles"]["prova"]
    assert (t["cells"], t["cells_measured"]) == (4, 3)
    assert t["status_2021_2024"]["bias"] == -1.0
    assert (t["physical_change_mean"], t["technical_change_mean"]) == (0.0, -1.0)
    assert t["status_minus_changes"]["bias"] == 0.0
    assert t["confidence_sealed_below_70"] == 1.0
    assert (t["cells_decrease_1pt"], t["cells_down_by_difference_1pt"]) == (0, 3)
    snapshots = list(folder.rglob("snapshot_1km_*.json"))
    assert len(snapshots) == 4
    name = hrl_compare.PRODUCTS["imd_2021"][0].format("E42N24")
    (old,) = (folder / name).glob("snapshot_1km_*.json")
    assert json.loads(old.read_text())["manifest"]["release_date"] == "2026-12-26"
    cells = json.loads(snapshots[0].read_text())["cells"]
    assert [c["status"] for c in cells].count("INCONCLUSIVE") == 1
    assert "| prova | 3/4 |" in next((tmp_path / "reports").glob("*.md")).read_text()
    # Rilanciarlo ridà gli stessi snapshot; senza i campioni fallisce e lo dice.
    assert await hrl_compare.run() == 0
    assert len(list(folder.rglob("snapshot_1km_*.json"))) == 4
    # Riscaricato un altro giorno: uno snapshot nuovo, il vecchio resta.
    _manifest(folder / name, "2026-12-27")
    assert await hrl_compare.run() == 0
    assert len(list((folder / name).glob("snapshot_1km_*.json"))) == 2
    # Un raster che non è quello scaricato si rifiuta.
    (tif,) = (folder / name).glob("*.tif")
    intatto = tif.read_bytes()
    tif.write_bytes(intatto + b"x")
    assert await hrl_compare.run() == 1
    tif.write_bytes(intatto)
    monkeypatch.setattr(hrl_compare, "TILES", {"altra": "E99N99"})
    assert await hrl_compare.run() == 1


def test_comuni_senza_ispra_si_contano_e_i_codici_si_controllano(tmp_path: Path) -> None:
    t = from_origin(X, Y, 100, 100)
    extent = box(X, Y - 2000, X + 2000, Y)
    v21 = np.tile(np.arange(20.0), (20, 1))
    native = {"imd_2021": (v21, t, extent), "imd_2024": (v21 + 1, t, extent)}
    comuni = {
        f"{i:06d}": (f"C{i}", box(X + 100 * i, Y - 500, X + 100 * (i + 1), Y - 100))
        for i in range(12)
    }
    path = tmp_path / "ispra.csv"
    testa = "istat_code,ha_2021,ha_2024,pct_2025,ha_2025\n"
    path.write_text(
        testa + "".join(f"{i:06d},{i + 1},{i + 1},{2 * i + 2},{i + 1}\n" for i in range(11))
    )
    out = hrl_compare.comuni_report(native, comuni, hrl_compare.read_ispra(path))
    assert (out["comuni"], out["without_ispra"]) == (11, 1)
    assert out["2024"] == {"spearman": 1.0, "mean_ispra": 12.0, "mean_hrl": 6.0}
    path.write_text(testa + "15146,1,1,1,1\n")
    with pytest.raises(ValueError, match="6 cifre"):
        hrl_compare.read_ispra(path)
