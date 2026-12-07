"""Quanto pesa ogni componente nel punteggio di una cella (#841).

La scheda della cella deve dire da dove viene il numero, e una «quota» ha
senso solo dove il motore **somma**: per le frane il punteggio V1 è
``Σ peso · componente``, quindi ogni addendo è una parte del totale. Alluvione
e incendio moltiplicano (la suscettibilità per l'innesco, il meteo per il
terreno): lì una quota non esiste, e disegnarla come barre additive sarebbe
una falsa spiegazione. Per quelle si risponde ``None`` e la scheda dice la
formula a parole.

I pesi vengono dallo YAML del pericolo, i valori dal breakdown ricostruito
dai ``factors`` della riga: niente si ricalcola, si divide soltanto. Se la
riga è stata scritta con un'altra versione del modello (pesi forse diversi)
o da un altro motore, non si può dire con quali pesi: ``None`` anche lì.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import ComponentBreakdown, breakdown_from_factors
from limen.core.scoring.regional_thresholds import RegionalThresholds, load_hazard_thresholds

log = get_logger(__name__)


class Contribution(BaseModel):
    """Un addendo del punteggio: la chiave è quella dei ``factors``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str
    value: float
    weight: float
    weighted: float
    #: ``weighted / weighted_sum``; ``None`` quando la somma è zero.
    share: float | None


class Contributions(BaseModel):
    """Le quote del punteggio di una cella, per un motore additivo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_version: str
    #: La somma pesata prima del tetto del cancello d'innesco: quando è più
    #: alta del punteggio, il punteggio è stato tagliato e lo si dice.
    weighted_sum: float
    items: list[Contribution]


def contributions(
    hazard: HazardType, factors: dict[str, Any], explanation: dict[str, Any]
) -> Contributions | None:
    """Le quote dei componenti, o ``None`` dove una quota non esiste."""
    try:
        thresholds = load_hazard_thresholds(hazard)
    except FileNotFoundError:
        return None
    if not isinstance(thresholds, RegionalThresholds):
        return None
    if explanation.get("model_version") != thresholds.model_version:
        return None
    try:
        breakdown = breakdown_from_factors(hazard, factors)
    except (ValueError, ValidationError) as exc:
        log.info("cell_explain.unreadable", hazard=hazard.value, error=str(exc))
        return None
    if not isinstance(breakdown, ComponentBreakdown):
        return None
    w = thresholds.weights
    pesi = {
        "s": (breakdown.s, w.static),
        "m": (breakdown.m, w.meteo),
        "e": (breakdown.e, w.seismic),
        "f": (breakdown.f, w.fire),
        "h": (breakdown.h, w.hydrology),
    }
    totale = sum(v * p for v, p in pesi.values())
    return Contributions(
        model_version=thresholds.model_version,
        weighted_sum=totale,
        items=[
            Contribution(
                key=k,
                value=v,
                weight=p,
                weighted=v * p,
                share=(v * p) / totale if totale > 0 else None,
            )
            for k, (v, p) in pesi.items()
        ],
    )
