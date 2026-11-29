"""La traduzione inglese, controllata sui numeri: spostata in limen-agents.

:mod:`limen_agents.chat.translator`: una traduzione si accetta solo se porta
esattamente gli stessi numeri, letti secondo la lingua. Qui restano i nomi
con cui Limen la importa; il metodo è ``translate``.
"""

from __future__ import annotations

from limen_agents.chat.translator import (
    StoryTranslator,
    Translation,
    numbers,
    numbers_within,
    readings,
    same_numbers,
)

Traduzione = Translation
TraduttoreRacconti = StoryTranslator
numeri = numbers
letture = readings
numeri_coincidono = same_numbers
numeri_dentro = numbers_within

__all__ = [
    "TraduttoreRacconti",
    "Traduzione",
    "letture",
    "numeri",
    "numeri_coincidono",
    "numeri_dentro",
]
