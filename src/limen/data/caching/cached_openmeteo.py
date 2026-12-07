"""Cache-first wrapper around :class:`OpenMeteoHttpClient`.

Key shape: ``meteo:{aoi_id}:{window_start_iso}:{window_end_iso}``.
TTL: 30 minutes (forecast volatility / freshness trade-off).

The wrapper conforms to the same Protocol as the underlying client so
callers can swap implementations freely.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from limen.core.logging import get_logger
from limen.data.caching.postgres_cache import DistributedCache, PostgresCache
from limen.integrations.openmeteo.client import OpenMeteoHttpClient
from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample

if TYPE_CHECKING:
    pass

log = get_logger(__name__)

DEFAULT_TTL_SECONDS = 30 * 60
_SNAPSHOT_ADAPTER = TypeAdapter(MeteoSnapshot)


def _snapshot_key(
    *,
    aoi_id: str,
    window_start: datetime,
    window_end: datetime,
    model: str | None = None,
) -> str:
    # `v2` = the sample shape that carries fire weather (#61). Without a
    # version in the key, an entry written before those columns existed would
    # be replayed as a snapshot with no temperature/humidity/wind and the FWI
    # step would degrade for a whole TTL with nothing saying why. `v3` (#857):
    # an hour the source returned as null stays null instead of 0.0 mm.
    key = f"meteo:v3:{aoi_id}:{window_start.isoformat()}:{window_end.isoformat()}"
    # Un ripiego della ridondanza (#859) nomina il suo modello: senza, la
    # serie ferma del modello primario in cache tornerebbe al posto sua. Il
    # modello configurato tiene la chiave di prima.
    return key if model is None else f"{key}:{model}"


def _api_key(*, aoi_id: str, as_of: date, days: int) -> str:
    return f"meteo:api:{aoi_id}:{as_of.isoformat()}:{days}"


class CachedOpenMeteoClient:
    """Cache-first decorator around :class:`OpenMeteoHttpClient`.

    Conforms to the :class:`OpenMeteoClient` Protocol. A second identical
    request within ``ttl_seconds`` is served from PostgresCache with zero
    HTTP calls.
    """

    def __init__(
        self,
        *,
        upstream: OpenMeteoHttpClient | None = None,
        cache: DistributedCache | None = None,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        self._upstream = upstream or OpenMeteoHttpClient()
        self._cache: DistributedCache = cache or PostgresCache()
        self._ttl = ttl_seconds

    async def get_meteo_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
        model: str | None = None,
    ) -> MeteoSnapshot | None:
        key = _snapshot_key(
            aoi_id=aoi_id, window_start=window_start, window_end=window_end, model=model
        )

        cached = await self._cache.get_json(key)
        if cached is not None:
            log.debug("openmeteo.cache.hit", key=key)
            return _SNAPSHOT_ADAPTER.validate_python(cached)

        log.debug("openmeteo.cache.miss", key=key)
        snapshot = await self._upstream.get_meteo_snapshot(
            aoi_id=aoi_id,
            bbox=bbox,
            window_start=window_start,
            window_end=window_end,
            model=model,
        )
        if snapshot is not None:
            await self._cache.set_json(
                key,
                snapshot.model_dump(mode="json"),
                ttl_seconds=self._ttl,
            )
        return snapshot

    async def get_rainfall_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        use_archive: bool = True,
        model: str | None = None,
    ) -> list[list[WeatherSample]]:
        """Uncached passthrough — per-node series change every cycle and the
        upstream already batches ~100 nodes per HTTP call."""
        return await self._upstream.get_rainfall_grid(
            nodes=nodes,
            window_start=window_start,
            window_end=window_end,
            use_archive=use_archive,
            model=model,
        )

    async def get_fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        use_archive: bool = True,
    ) -> list[list[WeatherSample]]:
        """Uncached passthrough, like the rainfall grid (#857: one weather interface)."""
        return await self._upstream.get_fire_weather_grid(
            nodes=nodes,
            window_start=window_start,
            window_end=window_end,
            use_archive=use_archive,
        )

    async def get_api(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> dict[str, float]:
        key = _api_key(aoi_id=aoi_id, as_of=as_of, days=days)

        cached = await self._cache.get_json(key)
        if cached is not None:
            log.debug("openmeteo.cache.hit", key=key)
            return dict(cached)

        log.debug("openmeteo.cache.miss", key=key)
        result: dict[str, float] = await self._upstream.get_api(
            aoi_id=aoi_id,
            bbox=bbox,
            as_of=as_of,
            days=days,
        )
        if result:
            await self._cache.set_json(key, result, ttl_seconds=self._ttl)
        return result
