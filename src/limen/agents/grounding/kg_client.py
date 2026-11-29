"""Il client del KG sidecar (``POST /query``): spostato in limen-agents.

:class:`limen_agents.grounding.KgClient` prende le impostazioni come
argomenti e un client HTTP da condividere. Qui resta il client che Limen
costruisce da :class:`KgSettings`: a ogni domanda chiede il client HTTP
condiviso (:class:`SharedHttpClient`), come prima, così il pool di
connessioni e lo User-Agent sono quelli di tutte le integrazioni e un
client chiuso e riaperto nel frattempo (``SharedHttpClient.aclose``) non
resta in mano al KG. Ogni errore dà un risultato vuoto, mai un'eccezione.
"""

from __future__ import annotations

from limen_agents.grounding import kg_client as _libreria
from limen_agents.grounding.schema import GroundingQuery, GroundingResult

from limen.config.settings import KgSettings
from limen.integrations._http import SharedHttpClient


class KgClient:
    """Il client di limen-agents con le impostazioni di Limen e il suo client HTTP."""

    def __init__(self, settings: KgSettings) -> None:
        self._settings = settings

    @property
    def settings(self) -> KgSettings:
        return self._settings

    async def query(self, query: GroundingQuery) -> GroundingResult:
        """Chiede al sidecar; un risultato vuoto per qualunque guasto."""
        s = self._settings
        client = _libreria.KgClient(
            base_url=s.base_url,
            thread_id=s.thread_id,
            timeout_seconds=s.timeout_seconds,
            api_token=s.api_token,
            enabled=s.enabled,
            http_client=await SharedHttpClient.get() if s.enabled else None,
        )
        return await client.query(query)


__all__ = ["KgClient"]
