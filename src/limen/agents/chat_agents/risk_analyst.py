"""L'analista del rischio: spostato in limen-agents (:mod:`limen_agents.chat.risk_analyst`).

Un oggetto JSON tipato (:class:`RiskAnalysis`) che riassume il breakdown del
motore, con le evidenze di :mod:`limen_core.evidence` quando ci sono, e un
ripiego neutro se il modello non risponde. Qui restano i nomi con cui Limen
lo importa.
"""

from __future__ import annotations

from limen_agents.chat.risk_analyst import (
    RiskAnalysis,
    RiskAnalystAgent,
    analyst_message,
    ungrounded_numbers,
)

ingresso = analyst_message
numeri_non_fondati = ungrounded_numbers

__all__ = ["RiskAnalysis", "RiskAnalystAgent", "ingresso", "numeri_non_fondati"]
