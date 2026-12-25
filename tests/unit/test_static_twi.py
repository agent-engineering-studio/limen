"""Il passo TWI del bootstrap statico (#712): D8 sul DTM riempito, a riquadri."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from shapely.geometry import box

from limen.integrations.dem import twi as twi_mod
from limen.integrations.static_bootstrap import fingerprint

_CFG = twi_mod.TwiConfig(
    resolution_m=10.0, tile_px=16, halo_px=4, min_slope_deg=0.1, aggregate="median", min_pixels=4
)


def _valley(rows: int = 40, cols: int = 41) -> np.ndarray[Any, np.dtype[np.float64]]:
    """Una valle a V che scende verso sud: crinali ai bordi est e ovest."""
    r, c = np.indices((rows, cols), dtype=np.float64)
    return 100.0 + 2.0 * np.abs(c - cols // 2) + 0.5 * (rows - r)


def test_the_valley_is_wetter_than_the_ridge() -> None:
    twi = twi_mod.twi_grid(_valley(), cellsize=10.0, min_slope_deg=0.1)
    axis = twi[30, 20]
    ridge = twi[30, 1]
    assert np.isfinite(axis) and np.isfinite(ridge)
    assert axis > ridge + 2.0


def test_the_cone_is_dry_at_the_top() -> None:
    r, c = np.indices((31, 31), dtype=np.float64)
    cone = 200.0 - np.hypot(r - 15, c - 15)
    twi = twi_mod.twi_grid(cone, cellsize=10.0, min_slope_deg=0.1)
    assert twi[15, 16] < twi[15, 28]


def test_a_flat_dem_uses_the_minimum_slope() -> None:
    flat = np.full((12, 12), 50.0)
    twi = twi_mod.twi_grid(flat, cellsize=10.0, min_slope_deg=0.1)
    assert np.all(np.isfinite(twi))
    acc = twi_mod.flow_accumulation(
        twi_mod.d8_receivers(twi_mod.fill_depressions(flat)), np.ones(144, dtype=bool)
    )
    # Ogni pixel della piana drena da qualche parte: nessun ciclo, nessun pixel perso.
    assert acc.max() > 1.0
    expected = np.log(acc.reshape(12, 12) * 10.0 / math.tan(math.radians(0.1)))
    np.testing.assert_allclose(twi, expected)


def test_a_pit_is_filled_and_drains_through() -> None:
    dem = _valley()
    dem[20, 20] -= 30.0
    filled = twi_mod.fill_depressions(dem)
    receivers = twi_mod.d8_receivers(filled)
    acc = twi_mod.flow_accumulation(receivers, np.ones(dem.size, dtype=bool))
    # Tutti i pixel finiscono a un'uscita: la somma sulle uscite è il totale.
    assert acc[receivers < 0].sum() == pytest.approx(dem.size)


def test_nodata_stays_nan() -> None:
    dem = _valley()
    dem[:5, :] = np.nan
    twi = twi_mod.twi_grid(dem, cellsize=10.0, min_slope_deg=0.1)
    assert np.all(np.isnan(twi[:5, :]))
    assert np.isfinite(twi[30, 20])


def _tiled(dem: np.ndarray[Any, np.dtype[np.float64]], tile: int, halo: int) -> Any:
    out = np.full(dem.shape, np.nan)

    def read(r0: int, c0: int, h: int, w: int) -> Any:
        return dem[r0 : r0 + h, c0 : c0 + w].copy()

    for r0, c0, core in twi_mod.iter_twi_tiles(
        read, dem.shape, cellsize=10.0, tile_px=tile, halo_px=halo, min_slope_deg=0.1
    ):
        out[r0 : r0 + core.shape[0], c0 : c0 + core.shape[1]] = core
    return out


def test_tiling_matches_the_untiled_result() -> None:
    rng = np.random.default_rng(7)
    dem = _valley() + rng.normal(0.0, 0.3, size=(40, 41))
    whole = twi_mod.twi_grid(dem, cellsize=10.0, min_slope_deg=0.1)
    # Il bordo copre tutto il raster: riquadri piccoli, stesso risultato.
    np.testing.assert_array_equal(_tiled(dem, tile=7, halo=41), whole)


def test_a_short_halo_only_truncates_the_upstream_area() -> None:
    dem = _valley()
    whole = twi_mod.twi_grid(dem, cellsize=10.0, min_slope_deg=0.1)
    tiled = _tiled(dem, tile=10, halo=3)
    assert np.all(np.isfinite(tiled))
    assert np.all(tiled <= whole + 1e-9)


def _write_dem(path: Path, dem: Any, *, x0: float, y0: float, size: float) -> None:
    import rasterio
    from rasterio.transform import from_origin

    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=dem.shape[0],
        width=dem.shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:3035",
        transform=from_origin(x0, y0, size, size),
        nodata=-9999.0,
    ) as dst:
        dst.write(dem.astype(np.float32), 1)


@pytest.mark.parametrize("how", ["mean", "median"])
def test_cell_twi_from_a_raster(tmp_path: Path, how: str) -> None:
    raster = tmp_path / "dtm.tif"
    x0, y0 = 4_000_000.0, 2_000_000.0
    # 5 m nativi, lavoro a 10 m: il fattore di media è 2.
    dem = np.repeat(np.repeat(_valley(40, 41), 2, axis=0), 2, axis=1)
    _write_dem(raster, dem, x0=x0, y0=y0, size=5.0)
    cells = {
        "ridge": box(x0, y0 - 300.0, x0 + 40.0, y0 - 200.0),
        "valley": box(x0 + 180.0, y0 - 300.0, x0 + 230.0, y0 - 200.0),
        "outside": box(x0 + 5_000.0, y0 - 300.0, x0 + 5_100.0, y0 - 200.0),
    }
    cfg = _CFG.model_copy(update={"aggregate": how})
    out = twi_mod.cell_twi(raster_path=raster, cells=cells, config=cfg, src_crs_epsg=3035)
    assert "outside" not in out
    assert out["valley"] > out["ridge"]


@pytest.mark.parametrize("how", ["mean", "median"])
def test_a_tile_whose_pixels_miss_every_cell_adds_nothing(how: str) -> None:
    """Un riquadro di costa: il riquadro tocca una cella, i pixel validi no."""
    aggregate = twi_mod._CellAggregate(2, how)  # type: ignore[arg-type]
    aggregate.add(np.array([], dtype=np.int64), np.array([], dtype=np.float64))
    assert aggregate.result(["a", "b"], 1) == {}
    aggregate.add(np.array([1, 1], dtype=np.int64), np.array([4.0, 6.0]))
    aggregate.add(np.array([], dtype=np.int64), np.array([], dtype=np.float64))
    assert aggregate.result(["a", "b"], 1) == {"b": 5.0}


def test_the_shipped_config_loads() -> None:
    cfg = twi_mod.load_twi_config()
    assert cfg.resolution_m > 0
    assert cfg.aggregate in ("mean", "median")


def test_a_missing_dem_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIMEN_DEM_RASTER", raising=False)

    def _no_db() -> Any:
        raise AssertionError("senza DTM il passo non tocca il database")

    monkeypatch.setattr(twi_mod, "acquire", _no_db)
    monkeypatch.setattr(twi_mod, "_load_cell_geometries", _no_db)
    assert asyncio.run(twi_mod.sync_twi_for_aois(aoi_ids=["it-test"])) == 0
    monkeypatch.setenv("LIMEN_DEM_RASTER", "/tmp/non-esiste-davvero.tif")
    assert asyncio.run(twi_mod.sync_twi_for_aois(aoi_ids=["it-test"])) == 0


def test_a_missing_dem_is_a_skip_of_the_twi_step(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIMEN_DEM_RASTER", raising=False)
    gate = fingerprint.StepGate("it-test", 100, force=False)
    fp = fingerprint.of_env_file("LIMEN_DEM_RASTER")
    assert asyncio.run(gate.needs("twi", fp)) is False
    assert gate.outcomes[0].step == "twi"
    assert gate.outcomes[0].ran is False


def test_an_unchanged_fingerprint_skips_the_twi_step(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _seen(source: str, dataset: str, version: str) -> object:
        assert (source, dataset) == (fingerprint.SOURCE, "twi:it-test")
        return object()

    monkeypatch.setattr(fingerprint.dataset_versions_repo, "find", _seen)
    gate = fingerprint.StepGate("it-test", 100, force=False)
    fp = fingerprint.Fingerprint(parts=("dtm:1:2", "config={}"))
    assert asyncio.run(gate.needs("twi", fp)) is False
    assert gate.outcomes[0].reason == "sorgente invariata"


def test_the_twi_config_is_part_of_the_version() -> None:
    gate = fingerprint.StepGate("it-test", 100, force=False)
    a = fingerprint.Fingerprint(parts=("dtm:1:2", "config=a"))
    b = fingerprint.Fingerprint(parts=("dtm:1:2", "config=b"))
    assert gate._version("twi", a) != gate._version("twi", b)
    assert "twi" in fingerprint.STEP_VERSION
