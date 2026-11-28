"""CORINE Land Cover: la classe prevalente per cella, da ``cell_terrain.landcover``.

``pixel_count`` distingue «nessuna copertura» da «copertura scarsa», così chi
chiama decide se scrivere la riga. I pareggi vanno al codice più piccolo.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cell_terrain.landcover import cell_landcover, majority_class
from shapely.geometry.base import BaseGeometry

from limen.core.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class CellLandUseStats:
    cell_id: str
    landuse_code: str | None
    pixel_count: int


def _majority_class(values: Any, *, nodata: float | None) -> tuple[str | None, int]:
    """``(codice prevalente, pixel validi)``: ``cell_terrain.landcover.majority_class``."""
    return majority_class(values, nodata=nodata)


def compute_landuse_stats(
    *,
    raster_path: Path,
    cells: dict[str, BaseGeometry],
    src_crs_epsg: int = 4326,
) -> list[CellLandUseStats]:
    """La classe CORINE prevalente di ogni cella."""
    out = [
        CellLandUseStats(c.cell_id, c.code, c.pixel_count)
        for c in cell_landcover(raster_path, cells, cells_crs=src_crs_epsg)
    ]
    log.info(
        "corine.zonal.done",
        raster=str(raster_path),
        cells_in=len(cells),
        cells_with_data=sum(1 for s in out if s.pixel_count > 0),
    )
    return out


__all__ = ["CellLandUseStats", "compute_landuse_stats"]
