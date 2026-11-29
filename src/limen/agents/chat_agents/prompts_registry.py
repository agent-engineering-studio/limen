"""Spostato in limen-agents: `limen_agents.chat.registry`.

I prompt (``<agente>.<pericolo>.it.md``) sono dati del pacchetto
``limen_agents.chat.prompts``: un pericolo senza il suo file esce senza
racconto (``has_narrative``). Questo nome resta per il codice che lo importa.
È lo stesso modulo, non una copia: chi lo sostituisce nei test sostituisce
quello vero.
"""

import sys

from limen_agents.chat import registry as _spostato
from limen_agents.chat.registry import *  # noqa: F403

sys.modules[__name__] = _spostato
