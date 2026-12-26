"""Una frana senza nessun dato del territorio non è misurata.

In un'installazione nuova il giro orario parte prima che i dati del territorio
siano scaricati, e il solo modello del terreno chiede ore: S vale 0 ovunque e la
mappa direbbe «tutto calmo». Il punteggio non cambia, cambia solo la risposta di
``measured()``. Basta un termine noto perché la cella torni misurata.
"""

from __future__ import annotations

from limen_core.models.risk import STATIC_TERMS

from limen.core.models.risk import ComponentBreakdown, HazardBreakdown


class SenzaTerritorioBreakdown(ComponentBreakdown):
    def measured(self) -> bool:
        return False


def segna_senza_territorio(breakdown: HazardBreakdown) -> HazardBreakdown:
    """Lo stesso breakdown, non misurato se è di frana e S non conosce nessun termine."""
    if not isinstance(breakdown, ComponentBreakdown):
        return breakdown
    if not set(STATIC_TERMS) <= set(breakdown.static_terms.ignoti or ()):
        return breakdown
    return SenzaTerritorioBreakdown.model_construct(**dict(breakdown))


__all__ = ["SenzaTerritorioBreakdown", "segna_senza_territorio"]
