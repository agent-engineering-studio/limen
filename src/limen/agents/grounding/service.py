"""Il grounding con la cache per (regione, meccanismo): spostato in limen-agents.

:class:`limen_agents.grounding.GroundingService` prende il client, la cache
e le impostazioni come argomenti; qui resta il costruttore di Limen, da
:class:`KgSettings` con la cache ``app_cache`` (:class:`DistributedCache`,
che ha i due metodi della :class:`~limen_agents.grounding.Cache` della
libreria). La chiave di cache non cambia (``kg.grounding.v1|…``): le righe
già scritte restano buone.
"""

from __future__ import annotations

from limen_agents.grounding import service as _libreria
from limen_agents.grounding.service import GroundingClient, cache_key

from limen.agents.grounding.kg_client import KgClient
from limen.config.settings import KgSettings
from limen.data.caching.postgres_cache import DistributedCache


class GroundingService(_libreria.GroundingService):
    """Il servizio di limen-agents costruito dalle impostazioni ``KG__*`` di Limen."""

    def __init__(
        self,
        *,
        settings: KgSettings,
        cache: DistributedCache,
        client: GroundingClient | None = None,
    ) -> None:
        super().__init__(
            client=client or KgClient(settings),
            cache=cache,
            enabled=settings.enabled,
            timeout_seconds=settings.timeout_seconds,
            cache_ttl_seconds=settings.cache_ttl_seconds,
            top_k=settings.top_k,
        )
        self._settings = settings

    @property
    def settings(self) -> KgSettings:
        return self._settings


__all__ = ["GroundingService", "cache_key"]
