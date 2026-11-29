"""Spostato in limen-agents: `limen_agents.grounding.schema`.

Questo nome resta per il codice che lo importa (l'ingest e i test). È lo
stesso modulo, non una copia: chi lo sostituisce nei test sostituisce quello
vero.
"""

import sys

from limen_agents.grounding import schema as _spostato
from limen_agents.grounding.schema import *  # noqa: F403

sys.modules[__name__] = _spostato
