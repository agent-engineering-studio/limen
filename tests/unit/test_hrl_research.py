from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from limen.integrations.imperviousness.research import (
    ProductMetadata,
    decode,
    sha256_file,
    snapshot,
    write_snapshot,
)


def metadata() -> ProductMetadata:
    return ProductMetadata(
        "density",
        2024,
        2024,
        "fixture",
        date(2026, 6, 11),
        "https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4",
        "synthetic fixture",
        "percent",
    )


def raster(path: Path, values: np.ndarray, *, res: int = 100) -> None:
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=values.shape[1],
        height=values.shape[0],
        count=1,
        dtype=values.dtype,
        crs="EPSG:3035",
        transform=from_origin(4000000, 2000000, res, res),
    ) as dst:
        dst.write(values, 1)


def test_density_zero_and_change_encoding() -> None:
    assert np.allclose(
        decode(np.array([0, 100, 240, 255]), "percent"),
        [0, 100, np.nan, np.nan],
        equal_nan=True,
    )
    assert np.allclose(
        decode(np.array([80, 100, 115, 201, 255]), "offset201"),
        [-20, 0, 15, 0, np.nan],
        equal_nan=True,
    )
    assert np.allclose(
        decode(np.array([-20, 0, 30, 255]), "signed"),
        [-20, 0, 30, np.nan],
        equal_nan=True,
    )


def test_partial_coverage_and_no_stale_values(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.tif"
    values = np.full((10, 30), 255, dtype="uint8")
    values[:, :5] = 0
    values[:, 5:10] = 100
    values[:, 10:15] = 0
    raster(path, values)
    data = snapshot(path, metadata(), min_coverage=0.75)
    a, b, c = data["cells"]
    assert a["mean"] == 50 and a["eligible"]
    assert b["mean"] == 0 and b["valid_fraction"] == 0.5 and not b["eligible"]
    assert c["mean"] is None and c["valid_fraction"] == 0
    assert data["manifest"]["sha256"] == sha256_file(path)
    assert a["x_min"] == 4000000 and a["y_min"] == 1999000
    new = tmp_path / "candidate_missing.tif"
    raster(new, np.full((10, 10), 255, dtype="uint8"))
    candidate = snapshot(new, metadata(), min_coverage=0.75)
    assert candidate["cells"][0]["mean"] is None
    assert candidate["manifest"]["status"] == "INCONCLUSIVE"


def test_release_cutoff_and_atomic_immutable_snapshot(tmp_path: Path) -> None:
    path = tmp_path / "synthetic.tif"
    raster(path, np.zeros((10, 10), dtype="uint8"))
    with pytest.raises(ValueError, match="cutoff"):
        snapshot(path, metadata(), min_coverage=0.75, cutoff=date(2025, 12, 31))
    data = snapshot(path, metadata(), min_coverage=0.75, cutoff=date(2026, 6, 11))
    output = tmp_path / "snapshot.json"
    write_snapshot(output, data)
    write_snapshot(output, data)
    assert json.loads(output.read_text()) == data
    with pytest.raises(FileExistsError):
        write_snapshot(output, {"other": True})
    assert json.loads(output.read_text()) == data


def test_native_10m_mean(tmp_path: Path) -> None:
    path = tmp_path / "synthetic_10m.tif"
    values = np.zeros((100, 100), dtype="uint8")
    values[:, 50:] = 100
    raster(path, values, res=10)
    data = snapshot(path, metadata(), min_coverage=1)
    assert data["cells"][0]["mean"] == 50
    assert data["cells"][0]["valid_fraction"] == 1
