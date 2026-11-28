"""Statistiche per cella da un DEM: quelle di ``cell_terrain.elevation``.

Quota, pendenza e curvatura medie e l'esposizione mediana dei pixel non piani
per cella; una cella senza pixel validi ha ``None`` e ``pixel_count`` 0. La
riproiezione costruita una volta per ciclo (``geom_reprojector``) è quella di
cell-terrain e la usano anche EMS, impermeabilizzazione e umidità.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from cell_terrain._reproject import reprojector
from cell_terrain.elevation import CellElevation, cell_elevation
from shapely.geometry.base import BaseGeometry

from limen.core.logging import get_logger

log = get_logger(__name__)

#: L'aggregato per cella che il bootstrap statico scrive: stessi campi.
CellDemStats = CellElevation


def geom_reprojector(*, src_crs: Any, dst_crs: Any) -> Callable[[BaseGeometry], BaseGeometry]:
    """La riproiezione 4326 → CRS del raster, costruita **una volta** per ciclo."""
    return reprojector(src_crs=src_crs, dst_crs=dst_crs)


def compute_cell_stats(
    *,
    raster_path: Path,
    cells: dict[str, BaseGeometry],
    src_crs_epsg: int = 4326,
    cellsize_override: float | None = None,
) -> list[CellDemStats]:
    """Le statistiche di ogni cella dal DEM in ``raster_path``: ``cell_terrain.cell_elevation``."""
    out = cell_elevation(raster_path, cells, cells_crs=src_crs_epsg, cellsize_m=cellsize_override)
    log.info(
        "dem.zonal.done",
        raster=str(raster_path),
        cells_in=len(cells),
        cells_with_data=sum(1 for s in out if s.pixel_count > 0),
    )
    return out


__all__ = ["CellDemStats", "compute_cell_stats", "geom_reprojector"]
