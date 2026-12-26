"""Una regione senza pendenza non ha frane misurate.

In un'installazione nuova il giro orario parte prima che il modello del terreno,
34 GB, sia arrivato; se lo scaricamento fallisce non arriva affatto. Gli altri
strati non bastano: dove l'inventario non ha frane vicine scrivono 0, S resta
quasi nulla e la mappa direbbe «calmo». Il punteggio non cambia, cambia la
risposta di ``measured()``.

Si guarda la regione e non la cella: qualche cella di costa senza terreno è
normale, una regione intera è un dato mai caricato.
"""

from __future__ import annotations

from collections.abc import Mapping

from limen.core.models.hazard import HazardType
from limen.core.models.risk import ComponentBreakdown, HazardBreakdown, StaticFactors


def senza_territorio(hazard: HazardType, static_by_cell: Mapping[str, StaticFactors]) -> bool:
    return hazard is HazardType.LANDSLIDE and all(
        sf.slope_deg is None for sf in static_by_cell.values()
    )


class SenzaTerritorioBreakdown(ComponentBreakdown):
    def measured(self) -> bool:
        return False


def non_misurato(breakdown: HazardBreakdown) -> HazardBreakdown:
    if not isinstance(breakdown, ComponentBreakdown):
        return breakdown
    return SenzaTerritorioBreakdown.model_construct(**dict(breakdown))


__all__ = ["SenzaTerritorioBreakdown", "non_misurato", "senza_territorio"]
