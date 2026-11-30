"""L'analista del rischio: spostato in limen-agents (:mod:`limen_agents.chat.risk_analyst`).

Un oggetto JSON tipato (:class:`RiskAnalysis`) che riassume il breakdown del
motore, con le evidenze di :mod:`limen_core.evidence` quando ci sono, e un
ripiego neutro se il modello non risponde. Con ``use_tools`` l'analista
sceglie le letture da sé (:class:`AnalystRun` dice quale percorso ha girato).
Qui restano i nomi con cui Limen lo importa.
"""

from __future__ import annotations

from limen_agents.chat.risk_analyst import (
    AnalystRun,
    RiskAnalysis,
    RiskAnalystAgent,
    analyst_message,
    ungrounded_numbers,
)

ingresso = analyst_message
numeri_non_fondati = ungrounded_numbers

__all__ = ["AnalystRun", "RiskAnalysis", "RiskAnalystAgent", "ingresso", "numeri_non_fondati"]
