"""Affidabilità del dato di una cella (#828): quanto fidarsi del punteggio.

Qualità del dato, non pericolo. Mette insieme tre cose già misurate altrove,
con :func:`limen_common.weakest` (la parte più debole decide):

* i **segnali** del breakdown (:meth:`HazardBreakdown.affidabilita`): le
  misure del giorno arrivate, i termini statici presenti, i ripieghi usati, e
  «non misurato» quando manca l'innesco;
* la **salute delle sorgenti**: quali dati di base sono caricati nella regione
  della cella (:class:`~limen.core.dati_di_base.DatoDiBase`, stato
  ``non_caricato``);
* la **copertura**: quanto il radar DPC vede la cella (il ``punteggio`` di
  :class:`~limen.integrations.dpc.cella.RadarCella`), solo dove il punteggio
  ha letto pioggia radar (:func:`radar_coverage`).

È metadato: non entra nel punteggio del V1 e non viene persistito. Lo
sfidante regionale (:mod:`limen.core.scoring.regional`) lo usa, se lo YAML lo
chiede, per smorzare il proprio adattamento.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from limen_common import Reliability, weakest
from pydantic import ValidationError

from limen.core.dati_di_base import DatoDiBase, StatoDato
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import HazardBreakdown, breakdown_from_factors

log = get_logger(__name__)


def _sorgenti(dati: Sequence[DatoDiBase]) -> Reliability | None:
    if not dati:
        return None
    assenti = [d for d in dati if d.stato is StatoDato.NON_CARICATO]
    return Reliability.of(
        1.0 - len(assenti) / len(dati),
        *(f"{d.nome}: dato non caricato nella regione" for d in assenti),
    )


def _copertura(radar: float | None) -> Reliability | None:
    if radar is None:
        return None
    motivi = () if radar >= 1.0 else ("il radar DPC vede la cella solo in parte",)
    return Reliability.of(radar, *motivi)


def cell_reliability(
    breakdown: HazardBreakdown | None,
    *,
    dati: Sequence[DatoDiBase] = (),
    radar: float | None = None,
) -> Reliability | None:
    """L'affidabilità della cella, o ``None`` se non c'è niente su cui dirla.

    ``None`` non vuol dire «affidabile»: vuol dire che la riga non registra
    segnali (scritta prima del #19) e non c'è altro da leggere.
    """
    parti = [
        p
        for p in (
            breakdown.affidabilita() if breakdown is not None else None,
            _sorgenti(dati),
            _copertura(radar),
        )
        if p is not None
    ]
    return weakest(*parti) if parti else None


def reliability_from_factors(
    hazard: HazardType,
    factors: Mapping[str, Any],
    *,
    dati: Sequence[DatoDiBase] = (),
    radar: float | None = None,
) -> Reliability | None:
    """Come :func:`cell_reliability`, dal blob ``factors`` di ``latest_risk``.

    Una lettura: una riga che non si ricostruisce non fa fallire la risposta,
    perde solo la parte dei segnali.
    """
    try:
        breakdown: HazardBreakdown | None = breakdown_from_factors(hazard, dict(factors))
    except (ValidationError, ValueError) as exc:
        log.warning("reliability.breakdown_unreadable", hazard=hazard.value, error=str(exc))
        breakdown = None
    return cell_reliability(breakdown, dati=dati, radar=radar)


def radar_coverage(punteggio: float | None, pioggia_letta_mm: float | None) -> float | None:
    """La copertura radar che conta: solo se il punteggio ha letto pioggia dal radar.

    Dove la pioggia viene dal modello, quanto il radar vede la cella non dice
    niente sul punteggio, e contarla abbasserebbe l'affidabilità per niente.
    """
    return punteggio if pioggia_letta_mm is not None else None


def reliability_weight(reliability: Reliability | None) -> float:
    """L'affidabilità come numero in [0, 1]: 0 se non misurata o ignota."""
    if reliability is None or reliability.score is None:
        return 0.0
    return reliability.score


__all__ = [
    "cell_reliability",
    "radar_coverage",
    "reliability_from_factors",
    "reliability_weight",
]
