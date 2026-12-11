"""L'estrattore: quali eventi reali raccontano i titoli della stampa (#347).

Spostato in limen-agents (:mod:`limen_agents.chat.event_extractor`): un
Message Batch per pericolo, e un secondo per confermare. Non decide che un
evento è verità: lo decide il codice di Limen (due testate, un comune che si
risolve). I ``Titolo`` di Google News sono gli ``Headline`` della libreria.
Qui restano i nomi con cui Limen lo importa; i metodi e gli argomenti sono
quelli della libreria (``extract``, ``confirm``, ``usage``, ``max_wait_s``).
``EstrattoreEventiChat`` fa lo stesso su un qualunque client della fabbrica.
"""

from __future__ import annotations

from limen_agents.chat.event_extractor import (
    HAZARD_NAME_IT,
    REGIONS,
    BatchUsage,
    ChatEventExtractor,
    EventExtractor,
    ExtractedEvent,
    Trigger,
    headline_list,
)

NOME_PERICOLO = HAZARD_NAME_IT
REGIONI = REGIONS
Consumo = BatchUsage
EstrattoreEventi = EventExtractor
EstrattoreEventiChat = ChatEventExtractor
EventoEstratto = ExtractedEvent
Innesco = Trigger
elenco = headline_list

__all__ = [
    "NOME_PERICOLO",
    "REGIONI",
    "Consumo",
    "EstrattoreEventi",
    "EstrattoreEventiChat",
    "EventoEstratto",
    "Innesco",
    "elenco",
]
