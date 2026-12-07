"""Il catalogo dei livelli della mappa: copertura e freschezza (#844).

Il registro dei livelli disegnabili sta nella SPA (``lib/overlays.ts``); qui
c'è ciò che solo il database sa: quante celle hanno ciascun dato statico del
catalogo (``config/dati.yaml``, lo stesso di ``limen data-status``) e quanto è
recente il rischio e la previsione di ogni pericolo.

Un dato la cui copertura non si è potuta leggere esce con ``loaded = None``:
«non so» non è «non caricato», e nemmeno «zero celle». La copertura scandisce
le 312.000 celle: sta in ``app_cache`` per :data:`CACHE_TTL_SECONDS`, perché
cambia solo quando si ricarica un dato statico.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from limen.config.catalogo_dati import CatalogoDati, carica_catalogo
from limen.core.installazione import regioni_senza
from limen.core.logging import get_logger
from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import copertura_repo, layers_repo
from limen.data.repos.copertura_repo import Copertura
from limen.data.repos.layers_repo import HazardFreshness

log = get_logger(__name__)

CACHE_TTL_SECONDS = 900
CACHE_KEY = "layers_coverage:v1"

_lock = asyncio.Lock()


def build(
    catalogo: CatalogoDati,
    copertura: Copertura | None,
    freshness: Mapping[str, HazardFreshness],
    *,
    now: datetime,
) -> dict[str, Any]:
    senza = regioni_senza(catalogo, copertura.per_regione) if copertura else {}
    static = []
    for v in catalogo.voci:
        per_cell = v.misura.colonna is not None
        static.append(
            {
                "id": v.id,
                "name": v.nome,
                "purpose": v.a_cosa_serve,
                "hazards": [h.value for h in v.pericoli],
                "level": v.livello.value,
                "source": v.fonte,
                "url": v.url,
                "licence": v.licenza,
                "attribution": v.attribuzione,
                # `flags`: una colonna booleana contata sui `true` (#473), dove il
                # numero non è una quota d'Italia coperta.
                "counted": "rows"
                if not per_cell
                else "flags"
                if v.misura.conta == "veri"
                else "cells",
                "loaded": copertura.totali.get(v.id) if copertura else None,
                "regions_missing": len(senza[v.id]) if per_cell and copertura else None,
            }
        )
    return {
        "generated_at": now.isoformat(),
        "total_cells": copertura.celle_totali if copertura else None,
        "regions": copertura.regioni if copertura else None,
        "static": static,
        "hazards": [
            {
                "hazard": hazard,
                "assessed_cells": f.assessed_cells,
                "unmeasured_cells": f.unmeasured_cells,
                "last_assessed_at": f.last_assessed_at.isoformat() if f.last_assessed_at else None,
                "last_forecast_at": f.last_forecast_at.isoformat() if f.last_forecast_at else None,
            }
            for hazard, f in sorted(freshness.items())
        ],
    }


async def load(now: datetime | None = None) -> dict[str, Any]:
    catalogo = carica_catalogo()
    copertura: Copertura | None
    try:
        copertura = await copertura_repo.leggi(catalogo)
    except Exception as exc:
        log.warning("integration.degraded", label="layers.coverage", error=str(exc))
        copertura = None
    return build(catalogo, copertura, await layers_repo.freshness(), now=now or datetime.now(UTC))


async def cached(cache: DistributedCache) -> dict[str, Any]:
    """Il catalogo da ``app_cache``, o rifatto e salvato. Una lettura degradata
    non si salva: la visita dopo riprova invece di servire «non so» per 15 minuti."""
    hit = await cache.get_json(CACHE_KEY)
    if isinstance(hit, dict):
        return hit
    async with _lock:
        hit = await cache.get_json(CACHE_KEY)
        if isinstance(hit, dict):
            return hit
        report: dict[str, Any] = json.loads(json.dumps(await load()))
        if report["total_cells"] is not None:
            await cache.set_json(CACHE_KEY, report, ttl_seconds=CACHE_TTL_SECONDS)
        return report


__all__ = ["CACHE_KEY", "CACHE_TTL_SECONDS", "build", "cached", "load"]
