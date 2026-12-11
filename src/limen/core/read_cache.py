"""Letture aggregate pesanti da ``app_cache``, con la chiave dell'ultimo calcolo.

Il quadro nazionale (``/api/report/national``) e la classifica dei comuni
(``/api/comuni``) sono le stesse per tutti i visitatori fra uno sweep e il
successivo, ma ognuno li ricalcolava: misurati l'11/12/2026 in produzione,
26-37 s il primo e 2-24 s il secondo, che sotto il carico delle tile della
mappa scadevano o rispondevano 500 (verifica della SPA, PR #1028).

Qui si calcolano una volta per impronta (``situation_repo.read_stamp``: ultimo
calcolo, ultimo rinfresco del rollup per comune, ultima corsa previsionale) e
per parametri, come ``cached_aoi_situation`` (#1021). Quattro regole:

* **la cache è un acceleratore, non una fonte**: se non risponde, in lettura
  o in scrittura, si calcola e basta;
* **un calcolo solo per volta per parametri**, nello stesso processo: chi
  arriva mentre è in corso aspetta quello invece di lanciarne un altro — anche
  se nel frattempo lo sweep ha scritto un'altra AOI e l'impronta è cambiata,
  altrimenti durante lo sweep ogni richiesta ne avvierebbe uno nuovo;
* **la chiave porta la build** (versione e ``LIMEN_COMMIT``): un deploy non
  serve un documento della forma vecchia, che con i default dello schema
  potrebbe leggersi calmo;
* **un calcolo fallito non diventa un quadro calmo**: si serve l'ultimo
  riuscito, al più di :data:`LAST_GOOD_TTL_SECONDS`, **dichiarato vecchio**
  (``stale``), e si scrive ``integration.degraded``; se non c'è, l'errore resta
  un errore. Una lista vuota direbbe «nessun comune sopra soglia», che è
  l'errore rassicurante di #143.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from limen.core.logging import get_logger
from limen.data.caching.postgres_cache import DistributedCache

log = get_logger(__name__)

#: Il rollup per comune si rinfresca al più ogni 5 minuti, la previsione 4 volte
#: al giorno e le allerte DPC / i conteggi degli alert nelle 24 ore non hanno
#: impronta: 5 minuti è quanto possono invecchiare al più.
READ_CACHE_TTL_SECONDS = 300
#: L'ultimo quadro riuscito, servito solo se il calcolo fallisce: due giri
#: orari al più, poi l'errore torna errore.
LAST_GOOD_TTL_SECONDS = 7_200
#: Il limite della classifica, lo stesso di ``comune_risk.top_comuni``: oltre,
#: la risposta è identica e non deve fare una chiave nuova.
MAX_COMUNI = 200

_inflight: dict[str, asyncio.Future[Any]] = {}


@dataclass(frozen=True)
class CachedRead:
    value: Any
    #: Vero se è l'ultimo calcolo riuscito servito perché quello nuovo è fallito.
    stale: bool = False


def build_id() -> str:
    from limen import __version__

    return f"{__version__}+{os.getenv('LIMEN_COMMIT') or 'dev'}"


def cache_key(name: str, build: str, params: dict[str, Any], stamp: str) -> str:
    """La chiave porta la build, i parametri in forma canonica e l'impronta."""
    return f"{name}:{build}:{_canonical(params)}:{stamp}"


def last_good_key(name: str, build: str, params: dict[str, Any]) -> str:
    return f"{name}:{build}:{_canonical(params)}:last"


def _canonical(params: dict[str, Any]) -> str:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), default=str)


async def cached_read(
    cache: DistributedCache | None,
    name: str,
    params: dict[str, Any],
    loader: Callable[[], Awaitable[Any]],
    *,
    stamp: Callable[[], Awaitable[str | None]] | None = None,
    store: Callable[[Any], bool] = lambda _v: True,
) -> CachedRead:
    """Il valore di ``loader()`` per ``params`` all'impronta corrente.

    ``store`` dice se un valore calcolato va salvato: la classifica di un'AOI
    che non esiste è vuota e non deve occupare una riga di ``app_cache``.
    """
    if stamp is None:
        from limen.data.repos.situation_repo import read_stamp

        stamp = read_stamp
    build = build_id()
    key: str | None = None
    if cache is not None:
        try:
            current = await stamp()
            if current is not None:
                key = cache_key(name, build, params, current)
                hit = await cache.get_json(key)
                if hit is not None:
                    return CachedRead(hit)
        except Exception as exc:
            log.warning("integration.degraded", label=f"{name}.cache_read", error=str(exc))
            key = None

    flight = f"{name}:{_canonical(params)}"
    task = _inflight.get(flight)
    if task is None:
        task = asyncio.ensure_future(
            _compute_and_store(cache, name, build, params, key, loader, store)
        )
        _inflight[flight] = task
        task.add_done_callback(lambda _t: _inflight.pop(flight, None))
    try:
        # Il client che chiude la connessione non cancella il calcolo degli altri.
        return CachedRead(await asyncio.shield(task))
    except Exception as exc:
        log.warning(
            "integration.degraded",
            label=f"{name}.compute",
            error=str(exc),
            error_type=type(exc).__name__,
        )
        stale = await _read_last_good(cache, name, build, params)
        if stale is None:
            raise
        return CachedRead(stale, stale=True)


async def _compute_and_store(
    cache: DistributedCache | None,
    name: str,
    build: str,
    params: dict[str, Any],
    key: str | None,
    loader: Callable[[], Awaitable[Any]],
    store: Callable[[Any], bool],
) -> Any:
    # Salva sotto l'impronta letta prima di cominciare: un valore calcolato
    # mentre lo sweep scriveva non finisce sotto l'impronta successiva.
    value = await loader()
    if cache is not None and key is not None and store(value):
        try:
            await cache.set_json(key, value, ttl_seconds=READ_CACHE_TTL_SECONDS)
            await cache.set_json(
                last_good_key(name, build, params), value, ttl_seconds=LAST_GOOD_TTL_SECONDS
            )
        except Exception as exc:
            log.warning("integration.degraded", label=f"{name}.cache_write", error=str(exc))
    return value


async def _read_last_good(
    cache: DistributedCache | None, name: str, build: str, params: dict[str, Any]
) -> Any:
    if cache is None:
        return None
    try:
        return await cache.get_json(last_good_key(name, build, params))
    except Exception as exc:
        log.warning("integration.degraded", label=f"{name}.last_good", error=str(exc))
        return None


async def cached_national_report(cache: DistributedCache | None, hazard: str) -> CachedRead:
    """Il quadro nazionale di ``mcp.tools.national_report``, una volta per sweep."""
    from limen.mcp.tools import national_report

    async def _load() -> Any:
        # Il giro JSON subito: la prima risposta ha la stessa forma della cache.
        return json.loads(json.dumps(await national_report(hazard), default=str))

    return await cached_read(cache, "report:national", {"hazard": hazard}, _load)


async def cached_top_comuni(
    cache: DistributedCache | None,
    *,
    aoi_id: str | None,
    limit: int,
    query: str | None,
    order: str,
    hazard: str | None,
    to_json: Callable[[list[dict[str, Any]]], Any],
) -> CachedRead:
    """La classifica dei comuni, una volta per sweep e per parametri.

    Una ricerca per nome non passa dalla cache: le chiavi le sceglierebbe chi
    scrive, e ognuna è una domanda fatta una volta. ``to_json`` porta le righe
    nella forma della risposta, così hit e calcolo rispondono uguale.
    """
    from limen.data.repos import comune_risk

    limit = max(1, min(limit, MAX_COMUNI))

    async def _load() -> Any:
        rows = await comune_risk.top_comuni(
            aoi_id=aoi_id, limit=limit, query=query, order=order, hazard=hazard
        )
        return to_json(rows)

    if query is not None:
        return CachedRead(await _load())
    params = {"aoi": aoi_id, "limit": limit, "order": order, "hazard": hazard}
    return await cached_read(
        cache,
        "comuni:list",
        params,
        _load,
        store=lambda v: aoi_id is None or bool(v.get("comuni")),
    )


__all__ = [
    "LAST_GOOD_TTL_SECONDS",
    "MAX_COMUNI",
    "READ_CACHE_TTL_SECONDS",
    "CachedRead",
    "build_id",
    "cache_key",
    "cached_national_report",
    "cached_read",
    "cached_top_comuni",
    "last_good_key",
]
