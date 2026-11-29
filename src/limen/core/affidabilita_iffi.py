"""Quanto fidarsi dell'inventario IFFI in un comune o in una regione (#669).

Spostato in limen-core: :mod:`limen_core.iffi`. Il modello ha gli stessi
campi in italiano (``livello``, ``frane``, ``lettura``, ``fonte``, ...),
perché sono il contratto JSON dell'API e della SPA; qui restano i nomi con
cui Limen lo importa.

Solo da mostrare: non cambia il peso di ``iffi_density_500`` né alcun
punteggio.
"""

from __future__ import annotations

from limen_core.iffi import NOT_MEASURED_IT, IffiReliability, Level, iffi_reliability

Livello = Level
AffidabilitaIffi = IffiReliability
affidabilita_iffi = iffi_reliability

#: Quello che la tabella non sa dire, in italiano.
NON_MISURATO: tuple[str, ...] = NOT_MEASURED_IT

__all__ = ["NON_MISURATO", "AffidabilitaIffi", "Livello", "affidabilita_iffi"]
