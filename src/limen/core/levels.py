"""Il cancello di livello della narrativa, puro (#78).

Lo usano il workflow (i nodi LLM dentro lo sweep) e il briefing asincrono di
`lab-agents`: la **stessa** regola, senza che `lab-agents` carichi il workflow
con i suoi passi di persistenza e d'allerta.
"""

from __future__ import annotations

from collections.abc import Mapping

_LEVEL_ORDER = ("None", "Low", "Moderate", "High", "VeryHigh")


def level_reached(cells_by_level: Mapping[str, int], min_level: str) -> bool:
    """True se almeno una cella sta al livello ``min_level`` o sopra.

    Due copie della soglia sarebbero divergite alla prima taratura di
    ``briefing_min_level``.
    """
    if min_level == "None":
        return True
    floor = _LEVEL_ORDER.index(min_level)
    return any(
        count > 0 and _LEVEL_ORDER.index(level) >= floor
        for level, count in cells_by_level.items()
        if level in _LEVEL_ORDER
    )
