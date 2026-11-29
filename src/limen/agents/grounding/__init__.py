"""KG grounding del briefing (V2.x), da limen-agents (:mod:`limen_agents.grounding`).

Superficie pubblica:

* :class:`KgClient` — il client del sidecar (``POST /query``) dalle
  impostazioni di Limen, sul client HTTP condiviso;
* :class:`GroundingService` — lo stesso con la cache ``app_cache`` per
  (regione, meccanismo);
* :func:`format_citations` — il blocco «Fonti» da accodare al briefing.

Solo consultivo: ogni errore dà un risultato vuoto, e un risultato vuoto è
«nessuna citazione», senza toccare i numeri.
"""

from limen.agents.grounding.format import format_citations
from limen.agents.grounding.kg_client import KgClient
from limen.agents.grounding.service import GroundingService

__all__ = ["GroundingService", "KgClient", "format_citations"]
