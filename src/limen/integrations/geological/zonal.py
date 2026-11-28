"""Litologia e distanza dalle faglie per cella, da ``cell_terrain.geology``.

* ``lithology``: l'etichetta che copre più area della cella;
* ``litho_weight``: il peso di :func:`litho_weight_for`, dalla taratura frane
  di Limen (la libreria non porta pesi);
* ``dist_faults_m``: metri dal centroide alla faglia più vicina, al massimo
  ``DISTANCE_CAP_M``.

Geometrie in EPSG:4326.
"""

from __future__ import annotations

from dataclasses import dataclass

from cell_terrain.geology import DISTANCE_CAP_M, LithologyPolygon, cell_geology, haversine_m
from shapely.geometry.base import BaseGeometry

from limen.core.logging import get_logger
from limen.integrations.geological.litho_weights import litho_weight_for

log = get_logger(__name__)

_haversine_m = haversine_m


@dataclass(frozen=True, slots=True)
class CellGeologicalStats:
    cell_id: str
    lithology: str | None
    litho_weight: float | None
    dist_faults_m: float | None


def compute_geological_stats(
    *,
    cells: dict[str, BaseGeometry],
    lithology_polygons: list[LithologyPolygon],
    faults: list[BaseGeometry] | None = None,
) -> list[CellGeologicalStats]:
    """Aggregate the geological dataset over every cell."""
    out = [
        CellGeologicalStats(g.cell_id, g.lithology, g.weight, g.distance_to_fault_m)
        for g in cell_geology(cells, lithology_polygons, faults, weight=litho_weight_for)
    ]
    log.info(
        "geological.zonal.done",
        cells=len(cells),
        with_lithology=sum(1 for s in out if s.lithology is not None),
        with_fault_distance=sum(1 for s in out if s.dist_faults_m is not None),
    )
    return out


__all__ = [
    "DISTANCE_CAP_M",
    "CellGeologicalStats",
    "LithologyPolygon",
    "compute_geological_stats",
]
