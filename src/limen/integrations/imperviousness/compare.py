"""Confronto dei campioni HRL 2021 e 2024 fra loro e con ISPRA (#1060).

Puro: raster e perimetri in ingresso, numeri in uscita. «Suolo consumato» ISPRA
e «suolo sigillato» HRL non sono la stessa grandezza: il primo conta anche
cantieri, cave e sterrati. Si confronta l'ordinamento dei comuni, non il valore.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from numpy.typing import NDArray
from rasterio.features import geometry_mask
from shapely.geometry import box
from shapely.geometry.base import BaseGeometry

from limen.integrations.imperviousness.research import Encoding, decode

Grid = NDArray[np.float64]


def read(path: Path, encoding: Encoding) -> tuple[Grid, Any, BaseGeometry]:
    """Il raster decodificato (ignoto = NaN), la trasformazione e il riquadro."""
    with rasterio.open(path) as src:
        if src.crs is None or src.crs.to_epsg() != 3035 or src.count != 1:
            raise ValueError(f"{path.name}: atteso un raster EPSG:3035 a una banda")
        band = src.read(1, masked=True)
        values = decode(np.asarray(band.data), encoding)
        values[np.ma.getmaskarray(band)] = np.nan
        return values, src.transform, box(*src.bounds)


def block_mean(values: Grid, factor: int, min_coverage: float) -> Grid:
    """La media di ogni blocco; NaN sotto la copertura minima."""
    rows, cols = values.shape
    if rows % factor or cols % factor:
        raise ValueError("il raster non si divide in blocchi interi")
    blocks = values.reshape(rows // factor, factor, cols // factor, factor)
    valid = np.isfinite(blocks)
    n = valid.sum(axis=(1, 3))
    total = np.where(valid, blocks, 0.0).sum(axis=(1, 3))
    mean = np.divide(total, n, out=np.full(n.shape, np.nan), where=n > 0)
    return np.asarray(np.where(n >= min_coverage * factor**2, mean, np.nan), dtype=np.float64)


def agreement(a: Grid, b: Grid) -> dict[str, Any]:
    """Quanto ``b`` si scosta da ``a`` dove ci sono tutti e due."""
    both = np.isfinite(a) & np.isfinite(b)
    if not both.any():
        return {"n": 0, "mean_a": None, "mean_b": None, "bias": None, "mae": None, "max_abs": None}
    d = b[both] - a[both]
    return {
        "n": int(both.sum()),
        "mean_a": round(float(a[both].mean()), 3),
        "mean_b": round(float(b[both].mean()), 3),
        "bias": round(float(d.mean()), 3),
        "mae": round(float(np.abs(d).mean()), 3),
        "max_abs": round(float(np.abs(d).max()), 2),
    }


def area_means(
    values: Grid, transform: Any, extent: BaseGeometry, areas: Mapping[str, BaseGeometry]
) -> dict[str, float]:
    """La media per area, solo per quelle tutte dentro il raster e tutte coperte."""
    out = {}
    for key, geom in areas.items():
        if not extent.contains(geom):
            continue
        inside = ~geometry_mask([geom], out_shape=values.shape, transform=transform)
        pixels = values[inside]
        if pixels.size and np.isfinite(pixels).all():
            out[key] = float(pixels.mean())
    return out


def rank_correlation(a: list[float], b: list[float]) -> float | None:
    """Spearman; ``None`` sotto dieci coppie o senza variazione."""
    from scipy.stats import spearmanr

    if len(a) < 10 or len(set(a)) < 2 or len(set(b)) < 2:
        return None
    return round(float(spearmanr(a, b).statistic), 3)


__all__ = ["agreement", "area_means", "block_mean", "rank_correlation", "read"]
