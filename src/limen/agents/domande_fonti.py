"""Le domande da porre ai server MCP delle librerie, per pericolo (#781).

Le domande sono dati: un server, uno strumento, gli argomenti con dei segnaposto
che si riempiono dal contesto dell'esecuzione. :data:`DOMANDE_PREDEFINITE` sono
quelle di partenza; ``settings.fonti_mcp.domande`` le sostituisce per pericolo.

I segnaposto:

- per cella: ``{lon}``, ``{lat}``, ``{cell_id}``, cioè il centroide di una delle
  celle in testa alla classifica (``celle`` dice quante; prime per punteggio);
- per l'area (``celle: 0``): ``{ovest}``, ``{sud}``, ``{est}``, ``{nord}``, il
  riquadro dell'area;
- per entrambe: ``{istante}`` (ISO, UTC), ``{giorno}`` (AAAA-MM-GG),
  ``{anno}``, ``{inizio_30g}`` (trenta giorni prima, ISO).

Un argomento che è esattamente un segnaposto prende il valore col suo tipo
(``"{lon}"`` diventa un float); dentro un testo più lungo è sostituito come
testo. Una domanda che chiede un segnaposto che il contesto non ha non parte.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

from limen.agents.fonti_mcp import Domanda
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext

log = get_logger(__name__)

#: Le domande di partenza: solo strumenti che chiedono un punto o un riquadro.
DOMANDE_PREDEFINITE: dict[str, list[dict[str, Any]]] = {
    "landslide": [
        {
            "server": "dpc_radar",
            "strumento": "rain_at",
            "argomenti": {"lon": "{lon}", "lat": "{lat}", "hours": 24},
            "celle": 3,
        },
        {
            "server": "ispra_idrogeo",
            "strumento": "landslides_near",
            "argomenti": {"lat": "{lat}", "lon": "{lon}", "radius_m": 1000, "limit": 5},
            "celle": 3,
        },
        {
            # Ogni ShakeMap letta pesa 5-18 MB: una cella, due terremoti.
            "server": "ingv_shakemap",
            "strumento": "history",
            "argomenti": {
                "longitude": "{lon}",
                "latitude": "{lat}",
                "start": "{inizio_30g}",
                "end": "{istante}",
                "min_magnitude": 4.0,
                "within_km": 50,
                "limit": 2,
            },
            "celle": 1,
        },
    ],
    "flood": [
        {
            "server": "dpc_radar",
            "strumento": "rain_at",
            "argomenti": {"lon": "{lon}", "lat": "{lat}", "hours": 24},
            "celle": 3,
        },
        {
            "server": "dpc_radar",
            "strumento": "storm_now",
            "argomenti": {"west": "{ovest}", "south": "{sud}", "east": "{est}", "north": "{nord}"},
            "celle": 0,
        },
    ],
    "wildfire": [
        {
            "server": "effis_client",
            "strumento": "fire_danger",
            "argomenti": {"lon": "{lon}", "lat": "{lat}", "day": "{giorno}"},
            "celle": 3,
        },
        {
            "server": "firms_client",
            "strumento": "fires_in_area",
            "argomenti": {
                "country": "Italy",
                "year": "{anno}",
                "bbox": ["{ovest}", "{sud}", "{est}", "{nord}"],
                "top_events": 3,
            },
            "celle": 0,
        },
    ],
}

_SEGNAPOSTO = re.compile(r"\{(\w+)\}")


class _MancaError(KeyError):
    """Un segnaposto che il contesto non sa riempire."""


def _riempi(valore: Any, valori: Mapping[str, Any]) -> Any:
    if isinstance(valore, str):
        intero = _SEGNAPOSTO.fullmatch(valore)
        if intero:
            if intero.group(1) not in valori:
                raise _MancaError(intero.group(1))
            return valori[intero.group(1)]

        def sostituisci(m: re.Match[str]) -> str:
            if m.group(1) not in valori:
                raise _MancaError(m.group(1))
            return str(valori[m.group(1)])

        return _SEGNAPOSTO.sub(sostituisci, valore)
    if isinstance(valore, Mapping):
        return {k: _riempi(v, valori) for k, v in valore.items()}
    if isinstance(valore, list | tuple):
        return [_riempi(v, valori) for v in valore]
    return valore


def _comuni(ctx: MonitoringContext) -> dict[str, Any]:
    t = ctx.valuation_time
    valori: dict[str, Any] = {
        "istante": t.isoformat(),
        "giorno": t.date().isoformat(),
        "anno": t.year,
        "inizio_30g": (t - timedelta(days=30)).isoformat(),
    }
    if ctx.bbox is not None:
        valori.update(zip(("ovest", "sud", "est", "nord"), ctx.bbox, strict=True))
    return valori


def prepara_domande(modelli: Sequence[Mapping[str, Any]], ctx: MonitoringContext) -> list[Domanda]:
    """Le domande dei ``modelli`` riempite dal contesto, nell'ordine dei modelli.

    Le celle sono quelle dell'``assessment`` in testa alla classifica, con il
    loro centroide in ``ctx.cell_centroids``; una cella senza centroide è
    saltata.
    """
    comuni = _comuni(ctx)
    celle = [
        (c.cell_id, ctx.cell_centroids[c.cell_id])
        for c in (ctx.assessment.top_cells if ctx.assessment else [])
        if c.cell_id in ctx.cell_centroids
    ]
    domande: list[Domanda] = []
    for modello in modelli:
        quante = int(modello.get("celle", 1))
        contesti = (
            [comuni]
            if quante == 0
            else [
                {**comuni, "cell_id": cid, "lon": lon, "lat": lat}
                for cid, (lon, lat) in celle[:quante]
            ]
        )
        for valori in contesti:
            try:
                argomenti = _riempi(dict(modello.get("argomenti", {})), valori)
            except _MancaError as manca:
                log.info(
                    "fonti_mcp.domanda_saltata",
                    server=modello["server"],
                    tool=modello["strumento"],
                    manca=str(manca),
                )
                continue
            domande.append(Domanda(modello["server"], modello["strumento"], argomenti))
    return domande


def modelli_per(
    hazard: str, configurati: Mapping[str, Sequence[Mapping[str, Any]]]
) -> list[Mapping[str, Any]]:
    """Le domande di un pericolo: quelle configurate, o le predefinite."""
    if hazard in configurati:
        return list(configurati[hazard])
    return list(DOMANDE_PREDEFINITE.get(hazard, []))


__all__ = ["DOMANDE_PREDEFINITE", "modelli_per", "prepara_domande"]
