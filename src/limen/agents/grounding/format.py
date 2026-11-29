"""Il blocco «Fonti» del briefing: spostato in limen-agents.

:func:`format_citations` e il suo inverso vivono in
:mod:`limen_agents.grounding.format`; qui restano i nomi con cui Limen li
importa.
"""

from __future__ import annotations

from limen_agents.grounding.format import format_citations, without_citations

senza_citazioni = without_citations

__all__ = ["format_citations", "senza_citazioni"]
