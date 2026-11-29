"""Il briefing in italiano: spostato in limen-agents (:mod:`limen_agents.chat.briefing`).

L'agente, il testo deterministico di ripiego e i controlli dei numeri del
racconto (la pioggia contro l'evento ricevuto, le cifre IFFI contro
l'affidabilità dell'inventario) sono della libreria. Qui restano i nomi con
cui Limen li importa e una cosa sola di Limen: il codice ISTAT della regione
di un'AOI si legge dal seme delle regioni (``limen.data.seed``), la stessa
fonte delle AOI che lo sweep valuta.
"""

from __future__ import annotations

from functools import cache

from limen_agents.chat import briefing as _libreria
from limen_agents.chat.briefing import (
    MAX_WORDS,
    MIN_WORDS,
    check_rain,
    count_words,
    deterministic_briefing,
    fallback_briefing,
    rain_facts,
    trim_to_max,
    with_idrogeo_source,
)
from limen_agents.llm.base import ChatClient
from limen_core.iffi import IffiReliability
from limen_core.models.context import AggregateAssessment

from limen.agents.grounding.service import GroundingService


@cache
def _cod_reg(aoi_id: str) -> int | None:
    """Il codice ISTAT della regione dell'AOI, dal seme; ``None`` se non è una regione."""
    from limen.data.seed.loader import load_regions

    for aoi in load_regions():
        if aoi.id == aoi_id:
            codice = aoi.metadata.get("cod_reg")
            return int(codice) if codice is not None else None
    return None


class BriefingAgent(_libreria.BriefingAgent):
    """L'agente di limen-agents con le regioni del seme di Limen."""

    def __init__(self, client: ChatClient, *, grounding: GroundingService | None = None) -> None:
        super().__init__(client, grounding=grounding, region_code=_cod_reg)


def affidabilita_regione(assessment: AggregateAssessment) -> IffiReliability | None:
    """Quanto fidarsi di IFFI nella regione dell'AOI (#669); solo per le frane."""
    return _libreria.region_iffi_reliability(assessment, _cod_reg)


def nota_affidabilita_iffi(assessment: AggregateAssessment) -> str:
    """La riga sull'affidabilità di IFFI che il modello riceve (#669); vuota se non serve."""
    return _libreria.iffi_reliability_note(assessment, _cod_reg)


briefing_di_ripiego = fallback_briefing
con_fonte_idrogeo = with_idrogeo_source
fatti_pioggia = rain_facts
controlla_pioggia = check_rain

__all__ = [
    "MAX_WORDS",
    "MIN_WORDS",
    "BriefingAgent",
    "affidabilita_regione",
    "briefing_di_ripiego",
    "con_fonte_idrogeo",
    "controlla_pioggia",
    "count_words",
    "deterministic_briefing",
    "fatti_pioggia",
    "nota_affidabilita_iffi",
    "trim_to_max",
]
