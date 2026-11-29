"""Gli agenti che raccontano, da limen-agents (:mod:`limen_agents.chat`).

* :class:`RiskAnalystAgent` — un :class:`RiskAnalysis` JSON tipato che
  riassume il breakdown numerico del motore;
* :class:`BriefingAgent` — il racconto in italiano, con le citazioni del KG
  e i numeri controllati.

Entrambi **non autorevoli**: riformulano soltanto l'uscita del motore
deterministico, e i test verificano che non cambino mai ``score`` né
``breakdown``. I moduli di questo pacchetto tengono i nomi con cui Limen li
importa; la logica e i prompt sono della libreria.
"""

from limen.agents.chat_agents.briefing import BriefingAgent
from limen.agents.chat_agents.risk_analyst import (
    RiskAnalysis,
    RiskAnalystAgent,
)

__all__ = ["BriefingAgent", "RiskAnalysis", "RiskAnalystAgent"]
