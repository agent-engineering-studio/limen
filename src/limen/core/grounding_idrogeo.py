"""Fonte e numeri dei dati IdroGEO nei testi di Limen (#671, #672).

Spostato in limen-core: :mod:`limen_core.idrogeo_grounding`, con le regole di
Limen per i nomi dell'affidabilità IFFI (``LIMEN_RULES``). Qui restano i nomi
con cui Limen lo importa.
"""

from __future__ import annotations

from limen_core.idrogeo_grounding import (
    LIMEN_RULES,
    Misquote,
    misattributed_numbers,
    source_of,
    unsupported_numbers,
)

REGOLE_LIMEN = LIMEN_RULES
fonte = source_of
numeri_non_trovati = unsupported_numbers
numeri_attribuiti_male = misattributed_numbers

__all__ = ["REGOLE_LIMEN", "Misquote", "fonte", "numeri_attribuiti_male", "numeri_non_trovati"]
