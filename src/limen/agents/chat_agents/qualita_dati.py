"""Il riepilogo notturno sulla qualità dei dati, detto in parole dall'AI (#421).

Spostato in limen-agents (:mod:`limen_agents.chat.data_quality`). Le righe
le scrive il codice (``core/qualita_dati.py``) e restano nel report; un
paragrafo con una cifra che le righe non contengono si scarta.
"""

from __future__ import annotations

from limen_agents.chat.data_quality import rephrase_data_quality

riformula = rephrase_data_quality

__all__ = ["riformula"]
