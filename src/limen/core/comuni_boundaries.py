"""I confini dei comuni del workspace (#848), in ``app_cache``.

Il workspace chiede solo i comuni fissati: una lettura per l'insieme, mai
tutti i 7.900. La chiave è l'insieme ordinato dei codici con la tolleranza,
così uno stesso link condiviso legge la cache invece del database.
"""

from __future__ import annotations

import asyncio
from typing import Any

from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import comune_risk

#: Quanti codici in una richiesta: il workspace ne fissa al massimo dodici.
MAX_CODES = 50
#: I confini cambiano con un decreto, non con uno sweep.
CACHE_TTL_SECONDS = 86_400

_lock = asyncio.Lock()


def cache_key(istat_codes: list[str], tolerance_m: int) -> str:
    return f"comuni_boundaries:v1:{tolerance_m}:{','.join(istat_codes)}"


async def cached_boundaries(
    cache: DistributedCache, istat_codes: list[str], *, tolerance_m: int
) -> dict[str, Any]:
    """Una FeatureCollection in EPSG:4326 con la tolleranza usata e i codici
    che non esistono, da ``app_cache`` o letta e salvata."""
    codes = sorted(set(istat_codes))
    key = cache_key(codes, tolerance_m)
    hit = await cache.get_json(key)
    if isinstance(hit, dict):
        return hit
    async with _lock:
        hit = await cache.get_json(key)
        if isinstance(hit, dict):
            return hit
        features = await comune_risk.comuni_boundaries(codes, tolerance_m=tolerance_m)
        found = {f["properties"]["istat_code"] for f in features}
        collection: dict[str, Any] = {
            "type": "FeatureCollection",
            "tolerance_m": tolerance_m,
            "missing": [c for c in codes if c not in found],
            "features": features,
        }
        await cache.set_json(key, collection, ttl_seconds=CACHE_TTL_SECONDS)
        return collection


__all__ = ["CACHE_TTL_SECONDS", "MAX_CODES", "cache_key", "cached_boundaries"]
