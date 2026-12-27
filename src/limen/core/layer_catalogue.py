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

from limen.config.catalogo_dati import CatalogoDati, Livello, carica_catalogo
from limen.core.installazione import regioni_senza
from limen.core.logging import get_logger
from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import copertura_repo, layers_repo
from limen.data.repos.copertura_repo import ComuneCoverage, Copertura
from limen.data.repos.layers_repo import HazardFreshness

log = get_logger(__name__)

CACHE_TTL_SECONDS = 900
CACHE_KEY = "layers_coverage:v2"
COMUNE_CACHE_KEY = "layers_coverage:comune:v1"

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
                # «avanzato» serve al modello in ombra o ai backtest, non alla mappa.
                "in_score": v.nel_punteggio and v.livello is not Livello.AVANZATO,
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


def build_comune(
    catalogo: CatalogoDati, coverage: ComuneCoverage | None, istat_code: str, *, now: datetime
) -> dict[str, Any]:
    """La copertura di un comune: la quota delle sue celle con il dato, la
    versione e la data dell'ultimo caricamento nella sua regione.

    ``coverage`` ``None`` è una lettura fallita: ogni dato esce «non so».
    Un comune senza celle ha copertura ``None``, non zero; un passo mai
    registrato in ``dataset_versions`` (dati caricati prima della #101, o a
    mano) ha versione e data ``None`` anche se le celle ci sono.
    """
    layers = []
    for v in copertura_repo.comune_layers(catalogo):
        share = coverage.with_value[v.id] / coverage.cells if coverage and coverage.cells else None
        step = coverage.steps.get(v.bootstrap_step) if coverage and v.bootstrap_step else None
        layers.append(
            {
                "id": v.id,
                "name": v.nome,
                "hazards": [h.value for h in v.pericoli],
                "level": v.livello.value,
                "source": v.fonte,
                "coverage": share,
                "version": step.version[:12] if step else None,
                "loaded_at": step.loaded_at.isoformat() if step else None,
            }
        )
    return {
        "generated_at": now.isoformat(),
        "istat_code": istat_code,
        "name": coverage.name if coverage else None,
        "aoi_id": coverage.aoi_id if coverage else None,
        "cells": coverage.cells if coverage else None,
        "layers": layers,
    }


async def load_comune(istat_code: str, now: datetime | None = None) -> dict[str, Any] | None:
    """``None`` se il comune non esiste; una lettura fallita degrada a «non so»
    su ogni dato (``cells`` ``None``), mai a una copertura zero."""
    catalogo = carica_catalogo()
    at = now or datetime.now(UTC)
    try:
        coverage = await copertura_repo.comune_coverage(catalogo, istat_code)
    except Exception as exc:
        log.warning("integration.degraded", label="layers.coverage.comune", error=str(exc))
        return build_comune(catalogo, None, istat_code, now=at)
    if coverage is None:
        return None
    return build_comune(catalogo, coverage, istat_code, now=at)


async def cached_comune(cache: DistributedCache, istat_code: str) -> dict[str, Any] | None:
    """Come :func:`cached`, per comune. Una lettura degradata non si salva."""
    key = f"{COMUNE_CACHE_KEY}:{istat_code}"
    hit = await cache.get_json(key)
    if isinstance(hit, dict):
        return hit
    loaded = await load_comune(istat_code)
    if loaded is None:
        return None
    report: dict[str, Any] = json.loads(json.dumps(loaded))
    if report["cells"] is not None:
        await cache.set_json(key, report, ttl_seconds=CACHE_TTL_SECONDS)
    return report


__all__ = [
    "CACHE_KEY",
    "CACHE_TTL_SECONDS",
    "COMUNE_CACHE_KEY",
    "build",
    "build_comune",
    "cached",
    "cached_comune",
    "load",
    "load_comune",
]
