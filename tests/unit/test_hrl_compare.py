"""Il confronto HRL (#1060) su raster sintetici: medie, ignoto, comuni e ISPRA."""

from __future__ import annotations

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
    (target / "manifest.json").write_text(json.dumps({"retrieved_at": "2026-12-26T09:00:00+00:00"}))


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
    values = {"imd_2021": 10, "imd_2024": 13, "imdc": 102, "imdcs": 101}
    for key, (name, *_rest) in hrl_compare.PRODUCTS.items():
        a = np.full((20, 20), values[key])
        a[:10, :10] = 255
        _write(folder, name.format("E42N24"), a, 100)
    _write(folder, hrl_compare.FINE.format("E42N24"), np.full((200, 200), 13), 10)
    _write(folder, hrl_compare.CONFIDENCE.format("E42N24"), np.full((200, 200), 60), 10)
    assert await hrl_compare.run() == 0
    (report,) = (tmp_path / "reports").glob("*.json")
    t = json.loads(report.read_text())["tiles"]["prova"]
    assert (t["cells"], t["cells_measured"]) == (4, 3)
    assert t["status_2021_2024"]["bias"] == 3.0
    assert (t["physical_change_mean"], t["technical_change_mean"]) == (2.0, 1.0)
    assert t["status_minus_changes"]["bias"] == 0.0
    assert t["confidence_sealed_below_70"] == 1.0
    snapshots = list(folder.rglob("snapshot_1km.json"))
    assert len(snapshots) == 4
    cells = json.loads(snapshots[0].read_text())["cells"]
    assert [c["status"] for c in cells].count("INCONCLUSIVE") == 1
    assert "| prova | 3/4 |" in next((tmp_path / "reports").glob("*.md")).read_text()
    # Rilanciarlo ridà gli stessi snapshot; senza i campioni fallisce e lo dice.
    assert await hrl_compare.run() == 0
    monkeypatch.setattr(hrl_compare, "TILES", {"altra": "E99N99"})
    assert await hrl_compare.run() == 1
