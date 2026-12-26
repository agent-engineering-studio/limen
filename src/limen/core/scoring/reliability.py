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

import math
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


_INNESCO_NON_ARRIVATO = "innesco non arrivato o territorio ignoto: il punteggio non dice «calmo»"


def cell_reliability(
    breakdown: HazardBreakdown | None,
    *,
    dati: Sequence[DatoDiBase] = (),
    radar: Reliability | None = None,
    measured: bool = True,
) -> Reliability | None:
    """L'affidabilità della cella, o ``None`` se non c'è niente su cui dirla.

    ``None`` non vuol dire «affidabile»: vuol dire che la riga non registra
    segnali (scritta prima del #19) e non c'è altro da leggere. ``measured``
    è il flag della riga (``latest_risk.measured``): falso ⇒ «non misurato»,
    qualunque cosa dicano le altre parti.
    """
    parti = [
        p
        for p in (
            breakdown.affidabilita() if breakdown is not None else None,
            _sorgenti(dati),
            radar,
            None if measured else Reliability.not_measured(_INNESCO_NON_ARRIVATO),
        )
        if p is not None
    ]
    return weakest(*parti) if parti else None


def reliability_from_factors(
    hazard: HazardType,
    factors: Mapping[str, Any],
    *,
    dati: Sequence[DatoDiBase] = (),
    radar: Reliability | None = None,
    measured: bool = True,
) -> Reliability | None:
    """Come :func:`cell_reliability`, dal blob ``factors`` di ``latest_risk``.

    Un breakdown che non si ricostruisce (un blob di un'altra versione di
    limen-core) è il pezzo che sa se l'innesco è arrivato: senza, le sorgenti
    e il radar da soli direbbero «buono» anche su una cella non misurata. Il
    risultato è allora ignoto (``None``), o «non misurato» se la riga lo dice.
    """
    try:
        breakdown = breakdown_from_factors(hazard, dict(factors))
    except (ValidationError, ValueError) as exc:
        log.warning("reliability.breakdown_unreadable", hazard=hazard.value, error=str(exc))
        return None if measured else Reliability.not_measured(_INNESCO_NON_ARRIVATO)
    return cell_reliability(breakdown, dati=dati, radar=radar, measured=measured)


def radar_coverage(punteggio: float | None, pioggia_letta_mm: float | None) -> Reliability | None:
    """La copertura radar che conta: solo se il punteggio ha letto pioggia dal radar.

    Dove la pioggia viene dal modello, quanto il radar vede la cella non dice
    niente sul punteggio, e contarla abbasserebbe l'affidabilità per niente.
    Pioggia letta dal radar ma cella fuori dal mosaico, o un punteggio che non
    è un numero in [0, 1]: non misurato, non un errore della risposta.
    """
    if pioggia_letta_mm is None:
        return None
    if punteggio is None:
        return Reliability.not_measured("cella fuori dal mosaico radar")
    if not math.isfinite(punteggio) or not 0.0 <= punteggio <= 1.0:
        log.warning("reliability.radar_score_invalid", value=punteggio)
        return Reliability.not_measured("copertura radar non leggibile")
    motivi = () if punteggio >= 1.0 else ("il radar DPC vede la cella solo in parte",)
    return Reliability.of(punteggio, *motivi)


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
