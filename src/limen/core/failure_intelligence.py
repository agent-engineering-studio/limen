"""Failure intelligence (#832): perché Limen ha mancato un evento, o ha
allertato dove non è successo niente di noto, letto dal breakdown salvato.

Tutto qui è puro e deterministico: le righe arrivano dal registro delle
verifiche (la misura congelata di ``anticipo.sql``) e da ``risk_assessments``,
le soglie dagli YAML dei pericoli, e la causa è una funzione di quei numeri.
Nessun LLM e nessun cambio al punteggio: il motore non si richiama, si
ricompone la sua formula dai componenti salvati e si dice quale termine ha
tenuto il punteggio sotto (o sopra) la classe che contava.

La ricomposizione è controllata: il punteggio ricostruito si confronta con
quello salvato, e uno scarto oltre la tolleranza (una riga di una versione del
modello con pesi diversi, un sensore) diventa il flag
``reconstruction_mismatch`` invece di una causa inventata.

Le cause, nell'ordine in cui si decidono per un evento mancato:

* ``corrected_not_remeasured`` — prima di tutto: ``event_corrections`` ha
  corretto data o comune dell'evento, e la misura congelata guardava un altro
  giorno o un altro comune. Non verificabile finché non si rifà (#866).
* ``history_missing`` / ``not_assessed`` / ``no_forecast_run`` — la pipeline:
  lo storico non c'è più, il pericolo non ha girato, nessuna corsa puntava
  all'evento. Non sono errori del modello.
* ``unmeasured`` — il dato dinamico non è arrivato (`measured()` falso): il
  neutro di un'integrazione degradata, l'unico errore in direzione
  rassicurante.
* ``no_evidence`` — nessuna riga con un breakdown da leggere.
* ``late_signal`` — il punteggio ha raggiunto la classe che serviva, ma solo
  nello sweep orario o troppo tardi per le previsioni.
* ``background_ceiling`` — il comune sta già nella classe più alta che il suo
  terreno può dare: anche con l'innesco al massimo la classe sopra il fondo
  non è raggiungibile. È un limite della scala e delle soglie, non della
  pioggia.
* ``static_unmapped`` / ``low_predisposition`` — il terreno (suscettibilità,
  combustibile) è troppo basso perché anche l'innesco al massimo porti la
  cella alla classe che serviva.
* ``trigger_gate`` — il cancello d'innesco della frana ha tagliato il
  punteggio al suo tetto.
* ``trigger_below_threshold`` — la pioggia, la portata o il FWI erano sotto
  quello che serviva: il caso ordinario, con lo scarto in evidenza.

Per un'allerta (o un evento colto) la domanda è l'opposta, cosa ha tenuto il
punteggio alto: ``trigger_driven``, ``predisposition_driven`` (frana: la quota
del terreno è la maggioranza del punteggio), ``other_component`` (sisma,
incendio pregresso, idrologia).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from limen_core.verification import event_outcome

from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    ComponentBreakdown,
    FloodBreakdown,
    WildfireBreakdown,
    breakdown_from_factors,
)
from limen.core.scoring.regional_thresholds import (
    FloodThresholds,
    HazardThresholds,
    RegionalThresholds,
    WildfireThresholds,
)
from limen.core.verifiche.esito import record

CLASS_ORDER: tuple[str, ...] = ("None", "Low", "Moderate", "High", "VeryHigh")
_CLASS_ATTR = {
    "None": "none",
    "Low": "low",
    "Moderate": "moderate",
    "High": "high",
    "VeryHigh": "very_high",
}

Kind = Literal["missed", "hit", "not_verifiable", "alert_without_event"]


class Cause(StrEnum):
    HISTORY_MISSING = "history_missing"
    NOT_ASSESSED = "not_assessed"
    NO_FORECAST_RUN = "no_forecast_run"
    UNMEASURED = "unmeasured"
    NO_EVIDENCE = "no_evidence"
    LATE_SIGNAL = "late_signal"
    BACKGROUND_CEILING = "background_ceiling"
    STATIC_UNMAPPED = "static_unmapped"
    LOW_PREDISPOSITION = "low_predisposition"
    TRIGGER_GATE = "trigger_gate"
    TRIGGER_BELOW_THRESHOLD = "trigger_below_threshold"
    TRIGGER_DRIVEN = "trigger_driven"
    PREDISPOSITION_DRIVEN = "predisposition_driven"
    OTHER_COMPONENT = "other_component"
    UNKNOWN = "unknown"
    CORRECTED_NOT_REMEASURED = "corrected_not_remeasured"


CAUSE_LABELS_IT: dict[Cause, str] = {
    Cause.HISTORY_MISSING: "storico assente (retention o prima dell'installazione)",
    Cause.NOT_ASSESSED: "pericolo non valutato nei giorni prima",
    Cause.NO_FORECAST_RUN: "nessuna corsa previsionale puntava all'evento",
    Cause.UNMEASURED: "input dinamico assente (non misurato)",
    Cause.NO_EVIDENCE: "nessun breakdown da leggere",
    Cause.LATE_SIGNAL: "segnale arrivato tardi (solo sweep o meno di 6 h)",
    Cause.BACKGROUND_CEILING: "fondo già al massimo raggiungibile dal terreno",
    Cause.STATIC_UNMAPPED: "suscettibilità di ripiego (cella non mappata)",
    Cause.LOW_PREDISPOSITION: "predisposizione statica troppo bassa",
    Cause.TRIGGER_GATE: "cancello d'innesco chiuso",
    Cause.TRIGGER_BELOW_THRESHOLD: "innesco sotto soglia",
    Cause.TRIGGER_DRIVEN: "spinto dall'innesco",
    Cause.PREDISPOSITION_DRIVEN: "spinto dalla predisposizione statica",
    Cause.OTHER_COMPONENT: "spinto da un altro componente (sisma, incendio, idrologia)",
    Cause.UNKNOWN: "causa ignota (formula non ricostruita)",
    Cause.CORRECTED_NOT_REMEASURED: "data o comune corretti dopo la verifica: misura non rifatta",
}

#: Il motivo di ``limen_core.verification.event_outcome`` per un evento non
#: verificabile, come causa di pipeline.
_PIPELINE_CAUSE: dict[str, Cause] = {
    "before_history": Cause.HISTORY_MISSING,
    "background_gone": Cause.HISTORY_MISSING,
    "no_cells": Cause.NOT_ASSESSED,
    "hazard_not_assessed": Cause.NOT_ASSESSED,
    "background_not_assessed": Cause.NOT_ASSESSED,
    "no_forecast_run": Cause.NO_FORECAST_RUN,
    "weather_missing": Cause.UNMEASURED,
}


@dataclass(frozen=True, slots=True)
class DiagnosisParams:
    """Le manopole della diagnosi, non del punteggio: dicono come leggere i
    numeri, e il report le stampa nella provenienza."""

    #: Uno scarto dalla soglia entro questo margine è «vicino alla soglia».
    near_margin: float = 0.05
    #: Frana: la predisposizione ha spinto il punteggio se ne fa almeno questa quota.
    static_share_majority: float = 0.5
    #: Scarto massimo fra il punteggio ricostruito e quello salvato.
    reconstruction_tolerance: float = 0.01


@dataclass(frozen=True, slots=True)
class Decomposition:
    """Un punteggio scomposto nei termini della formula del suo pericolo.

    ``predisposition`` è il moltiplicatore del terreno (incendio, alluvione) o
    S (frana); ``static_part`` è la quota additiva del terreno, solo frana.
    ``ceiling`` è il punteggio con l'innesco al massimo e il resto fermo.
    """

    hazard: HazardType
    score: float
    reconstructed: float
    trigger_name: str
    trigger: float
    predisposition: float
    ceiling: float
    measured: bool
    static_part: float | None = None
    trigger_part: float | None = None
    other_part: float = 0.0
    #: Il divisore dell'innesco nella formula (frana: w_M; gli altri: il terreno).
    trigger_scale: float = 1.0
    capped: bool = False
    #: Frana: lo YAML vuole la cumulata relativa, ma la riga ha usato Caine
    #: (cella senza riferimento, o nessuna ora di pioggia letta nella finestra).
    trigger_fallback: bool = False
    mapped: bool = True
    missing_signals: tuple[str, ...] = ()
    signals: dict[str, Any] = field(default_factory=dict)

    @property
    def residual(self) -> float:
        return abs(self.reconstructed - self.score)

    def trigger_needed(self, cutoff: float) -> float | None:
        """L'innesco che avrebbe portato il punteggio a ``cutoff``, il resto
        fermo; ``None`` se il terreno non lo consente a nessun innesco."""
        if self.trigger_scale <= 0.0:
            return None
        base = (self.static_part or 0.0) + self.other_part
        need = (cutoff - base) / self.trigger_scale
        return need if need <= 1.0 else None


def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, int | float) and not isinstance(x, bool) else None


def _missing(segnali: Mapping[str, bool]) -> tuple[str, ...]:
    return tuple(sorted(k for k, v in segnali.items() if not v))


def _landslide(
    b: ComponentBreakdown, score: float, t: RegionalThresholds, tol: float
) -> Decomposition:
    w = t.weights
    static_part = w.static * b.s
    trigger_part = w.meteo * b.m
    other = w.seismic * b.e + w.fire * b.f + w.hydrology * b.h
    uncapped = min(max(static_part + trigger_part + other, 0.0), 1.0)
    mt = b.meteo_terms
    innesco = mt.cumulata_norm if mt.cumulata_norm is not None else mt.caine_norm
    gate = t.cancello_innesco
    capped = (
        gate is not None
        and uncapped - score > tol
        and abs(score - gate.tetto) <= tol
        and innesco <= gate.soglia
    )
    reconstructed = min(uncapped, gate.tetto) if capped and gate is not None else uncapped
    evento = mt.evento_pioggia
    return Decomposition(
        hazard=HazardType.LANDSLIDE,
        score=score,
        reconstructed=reconstructed,
        trigger_name="meteo",
        trigger=b.m,
        predisposition=b.s,
        ceiling=min(static_part + w.meteo + other, 1.0),
        measured=b.measured(),
        static_part=static_part,
        trigger_part=trigger_part,
        other_part=other,
        trigger_scale=w.meteo,
        capped=capped,
        trigger_fallback=t.cumulata is not None and mt.cumulata_norm is None,
        missing_signals=_missing(b.segnali()),
        signals={
            "s": b.s,
            "m": b.m,
            "e": b.e,
            "f": b.f,
            "h": b.h,
            "k": b.k,
            "innesco": innesco,
            "innesco_da": "cumulata" if mt.cumulata_norm is not None else "caine",
            "cancello_soglia": gate.soglia if gate is not None else None,
            "api_factor": mt.api_factor,
            "soil_factor": mt.soil_factor,
            "pioggia_evento_mm": evento.cumulata_mm if evento is not None else None,
            "durata_evento_h": evento.durata_h if evento is not None else None,
        },
    )


def _wildfire(b: WildfireBreakdown, score: float, t: WildfireThresholds) -> Decomposition:
    w = t.weights
    terrain = w.base + w.fuel * b.fuel + w.slope * b.slope
    reconstructed = min(b.fwi_norm * terrain, 1.0)
    ceiling = min(terrain, 1.0)
    gate = t.very_high
    fw = b.fire_weather
    if gate is not None and terrain >= gate.terrain_min:
        ceiling = max(ceiling, t.classes.very_high.lo)
        if fw is not None and fw.fwi >= gate.fwi_min:
            reconstructed = max(reconstructed, t.classes.very_high.lo)
    return Decomposition(
        hazard=HazardType.WILDFIRE,
        score=score,
        reconstructed=reconstructed,
        trigger_name="fwi",
        trigger=b.fwi_norm,
        predisposition=terrain,
        ceiling=ceiling,
        measured=b.measured(),
        trigger_scale=terrain,
        missing_signals=_missing(b.segnali()),
        signals={
            "fwi": fw.fwi if fw is not None else None,
            "ffmc": fw.ffmc if fw is not None else None,
            "dc": fw.dc if fw is not None else None,
            "fuel": b.fuel,
            "slope": b.slope,
            "spinup": b.spinup,
        },
    )


def _flood(b: FloodBreakdown, score: float, t: FloodThresholds) -> Decomposition:
    floor = t.susceptibility.floor
    susc = 0.0 if b.susceptibility < floor else b.susceptibility
    raw_sp = b.pluvial_susceptibility if b.pluvial_susceptibility is not None else b.susceptibility
    susc_p = 0.0 if raw_sp < floor else raw_sp
    da_fiume = susc * b.fluvial
    da_pioggia = susc_p * b.pluvial
    pluvial_wins = da_pioggia >= da_fiume
    return Decomposition(
        hazard=HazardType.FLOOD,
        score=score,
        reconstructed=min(max(da_fiume, da_pioggia), 1.0),
        trigger_name="pluvial" if pluvial_wins else "fluvial",
        trigger=max(b.pluvial, b.fluvial),
        predisposition=susc_p if pluvial_wins else susc,
        ceiling=min(max(susc, susc_p), 1.0),
        measured=b.measured(),
        trigger_scale=max(susc, susc_p),
        mapped=b.mapped,
        missing_signals=_missing(b.segnali()),
        signals={
            "pluvial": b.pluvial,
            "fluvial": b.fluvial,
            "rain_mm": b.rain_mm,
            "rain_threshold_mm": b.rain_threshold_mm,
            "rain_saturation_mm": b.rain_saturation_mm,
            "rain_observed_mm": b.rain_observed_mm,
            "discharge_ratio": b.discharge_ratio,
            "post_fire_multiplier": b.post_fire_multiplier,
        },
    )


def decompose(
    hazard: HazardType,
    factors: Mapping[str, Any],
    score: float,
    thresholds: HazardThresholds,
    params: DiagnosisParams | None = None,
) -> Decomposition | None:
    """Il breakdown di una riga salvata, scomposto; ``None`` se la riga non
    si rilegge come un breakdown del suo pericolo (righe storiche)."""
    tol = (params or DiagnosisParams()).reconstruction_tolerance
    try:
        b = breakdown_from_factors(hazard, dict(factors))
    except ValueError:
        return None
    if isinstance(b, ComponentBreakdown) and isinstance(thresholds, RegionalThresholds):
        return _landslide(b, score, thresholds, tol)
    if isinstance(b, WildfireBreakdown) and isinstance(thresholds, WildfireThresholds):
        return _wildfire(b, score, thresholds)
    if isinstance(b, FloodBreakdown) and isinstance(thresholds, FloodThresholds):
        return _flood(b, score, thresholds)
    return None


def class_cutoff(thresholds: HazardThresholds, cls: str) -> float:
    lo: float = getattr(thresholds.classes, _CLASS_ATTR[cls]).lo
    return lo


def target_class(background: str | None) -> str | None:
    """La classe che avrebbe fatto dell'evento un evento previsto: una sopra
    il fondo, e almeno Moderato; ``None`` se il fondo è già la più alta."""
    rank = CLASS_ORDER.index(background) if background in CLASS_ORDER else 0
    target = max(rank + 1, CLASS_ORDER.index("Moderate"))
    return CLASS_ORDER[target] if target < len(CLASS_ORDER) else None


@dataclass(frozen=True, slots=True)
class Evidence:
    """Una riga letta: da dove viene, quando, quale cella, e la scomposizione."""

    source: Literal["forecast", "sweep", "alert"]
    at: str | None
    cell: str | None
    score: float
    cls: str | None
    decomposition: Decomposition | None
    horizon_h: int | None = None


@dataclass(frozen=True, slots=True)
class Diagnosis:
    case: str
    hazard: HazardType
    kind: Kind
    cause: Cause
    when: datetime | None = None
    place: str | None = None
    esito: str | None = None
    background: str | None = None
    forecast_max: str | None = None
    target: str | None = None
    #: Quanto mancava alla soglia della classe ``target`` (negativo = superata).
    gap: float | None = None
    #: L'innesco che serviva, sulla scala del termine d'innesco.
    trigger_needed: float | None = None
    flags: tuple[str, ...] = ()
    evidence: Evidence | None = None
    note: str = ""
    #: L'AOI del caso (``it-liguria``), per raggruppare gli errori per regione (#875).
    region: str | None = None


def _evidence_from_measure(
    hazard: HazardType,
    misura: Mapping[str, Any],
    thresholds: HazardThresholds,
    params: DiagnosisParams,
) -> list[Evidence]:
    out: list[Evidence] = []
    for c in misura.get("corse") or []:
        fattori = c.get("fattori")
        score = _num(c.get("score"))
        if not isinstance(fattori, dict) or score is None:
            continue
        out.append(
            Evidence(
                source="forecast",
                at=c.get("run_at"),
                cell=c.get("cella"),
                score=score,
                cls=c.get("classe"),
                decomposition=decompose(hazard, fattori, score, thresholds, params),
                horizon_h=c.get("horizon_h"),
            )
        )
    picco = misura.get("adesso_picco")
    if isinstance(picco, dict) and isinstance(picco.get("fattori"), dict):
        score = _num(picco.get("score"))
        if score is not None:
            out.append(
                Evidence(
                    source="sweep",
                    at=picco.get("t"),
                    cell=picco.get("cella"),
                    score=score,
                    cls=picco.get("classe"),
                    decomposition=decompose(hazard, picco["fattori"], score, thresholds, params),
                )
            )
    return out


def _best(evidence: Sequence[Evidence]) -> Evidence | None:
    """La riga più alta: è quella che è andata più vicina alla soglia. A
    parità di punteggio vince la previsione, che è ciò che il metro conta."""
    if not evidence:
        return None
    return max(evidence, key=lambda e: (e.score, e.source == "forecast"))


def _place_flags(precisione_ora: str | None, precisione_luogo: str | None) -> list[str]:
    flags = []
    if precisione_luogo == "P100":
        flags.append("imprecise_place")
    if precisione_ora == "T3":
        flags.append("imprecise_time")
    return flags


def _decomp_flags(d: Decomposition | None, params: DiagnosisParams) -> list[str]:
    if d is None:
        return ["factors_unreadable"]
    flags = []
    if d.residual > params.reconstruction_tolerance:
        flags.append("reconstruction_mismatch")
    if d.missing_signals:
        flags.append("missing_signals")
    if not d.mapped:
        flags.append("unmapped")
    if d.trigger_fallback:
        flags.append("caine_fallback")
    return flags


def _fmt(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def _why_low(d: Decomposition, target_cutoff: float, background: str | None, ev: Evidence) -> Cause:
    if ev.score >= target_cutoff:
        return Cause.LATE_SIGNAL
    if d.ceiling < target_cutoff:
        if background in CLASS_ORDER and CLASS_ORDER.index(background) >= CLASS_ORDER.index(
            "Moderate"
        ):
            return Cause.BACKGROUND_CEILING
        return Cause.STATIC_UNMAPPED if not d.mapped else Cause.LOW_PREDISPOSITION
    if d.capped:
        return Cause.TRIGGER_GATE
    return Cause.TRIGGER_BELOW_THRESHOLD


def why_high(d: Decomposition | None, params: DiagnosisParams) -> Cause:
    """Cosa ha tenuto alto un punteggio. Per i motori moltiplicativi (incendio,
    alluvione) è sempre l'innesco, per costruzione: il terreno solo modula, e
    il ramo (pioggia, fiume, FWI) lo dice ``trigger_name``."""
    if d is None:
        return Cause.UNKNOWN
    if not d.measured:
        return Cause.UNMEASURED
    if d.static_part is None or d.trigger_part is None:
        return Cause.TRIGGER_DRIVEN
    total = d.static_part + d.trigger_part + d.other_part
    if total <= 0.0:
        return Cause.UNKNOWN
    if d.static_part / total >= params.static_share_majority:
        return Cause.PREDISPOSITION_DRIVEN
    if d.other_part > d.trigger_part:
        return Cause.OTHER_COMPONENT
    return Cause.TRIGGER_DRIVEN


def _note(d: Decomposition | None, cause: Cause, gap: float | None, need: float | None) -> str:
    label = CAUSE_LABELS_IT[cause]
    if d is None:
        return label
    parts = [label, f"punteggio {_fmt(d.score)}"]
    if gap is not None:
        parts.append(f"scarto dalla soglia {_fmt(gap)}")
    parts.append(f"{d.trigger_name} {_fmt(d.trigger)}")
    if need is not None and cause is Cause.TRIGGER_BELOW_THRESHOLD:
        parts.append(f"ne serviva {_fmt(need)}")
    parts.append(f"predisposizione {_fmt(d.predisposition)}")
    if d.static_part is not None:
        parts.append(f"quota del terreno {_fmt(d.static_part)}")
    parts.append(f"tetto con innesco pieno {_fmt(d.ceiling)}")
    return "; ".join(parts)


def diagnose_event(
    *,
    slug: str,
    hazard: HazardType,
    esito: str,
    misura: Mapping[str, Any],
    thresholds: HazardThresholds,
    params: DiagnosisParams | None = None,
    when: datetime | None = None,
    place: str | None = None,
    precisione_ora: str | None = None,
    precisione_luogo: str | None = None,
    extra_flags: Iterable[str] = (),
    corrected: bool = False,
) -> Diagnosis:
    """La diagnosi di un evento del registro delle verifiche, dalla sua misura
    congelata: non serve che lo storico sia ancora nel database.

    ``corrected``: data o comuni corretti da ``event_corrections`` (#866). La
    misura congelata guardava un altro giorno o un altro comune, quindi la
    sua causa non vale: ``corrected_not_remeasured``, finché non si rifà."""
    p = params or DiagnosisParams()
    background = misura.get("fondo_classe_max")
    forecast_max = misura.get("classe_prevista_max")
    flags = _place_flags(precisione_ora, precisione_luogo) + list(extra_flags)
    common: dict[str, Any] = {
        "case": slug,
        "hazard": hazard,
        "when": when,
        "place": place,
        "esito": esito,
        "background": background,
        "forecast_max": forecast_max,
    }

    if corrected:
        cause = Cause.CORRECTED_NOT_REMEASURED
        return Diagnosis(
            kind="not_verifiable",
            cause=cause,
            flags=tuple(flags),
            note=CAUSE_LABELS_IT[cause],
            **common,
        )
    if esito == "non_verificabile":
        reason = event_outcome(record(dict(misura))).reason
        cause = _PIPELINE_CAUSE.get(reason, Cause.UNKNOWN)
        return Diagnosis(
            kind="not_verifiable",
            cause=cause,
            flags=tuple(flags),
            note=f"{CAUSE_LABELS_IT[cause]} ({reason})",
            **common,
        )

    evidence = _evidence_from_measure(hazard, misura, thresholds, p)
    measured = [e for e in evidence if e.decomposition is not None and e.decomposition.measured]
    # Una riga non misurata vale il terreno da solo: non può essere la più
    # vicina alla soglia per merito della pioggia, e non deve nascondere una
    # previsione misurata più bassa.
    best = _best(measured) or _best(evidence)

    if esito in ("anticipata", "contemporanea"):
        d = best.decomposition if best is not None else None
        cause = why_high(d, p)
        return Diagnosis(
            kind="hit",
            cause=cause,
            flags=tuple(flags + _decomp_flags(d, p)),
            evidence=best,
            note=_note(d, cause, None, None),
            **common,
        )

    target = target_class(background)
    if not measured and (
        int(misura.get("adesso_non_misurato") or 0) > 0
        or any(e.decomposition is not None for e in evidence)
    ):
        cause = Cause.UNMEASURED
        d = best.decomposition if best is not None else None
        return Diagnosis(
            kind="missed",
            cause=cause,
            target=target,
            flags=tuple(flags + _decomp_flags(d, p)),
            evidence=best,
            note=_note(d, cause, None, None),
            **common,
        )
    if best is None or best.decomposition is None:
        cause = Cause.NO_EVIDENCE
        return Diagnosis(
            kind="missed",
            cause=cause,
            target=target,
            flags=tuple(flags + (["factors_unreadable"] if best is not None else [])),
            evidence=best,
            note=CAUSE_LABELS_IT[cause],
            **common,
        )
    d = best.decomposition
    if target is None:
        cause = Cause.BACKGROUND_CEILING
        return Diagnosis(
            kind="missed",
            cause=cause,
            flags=tuple(flags + _decomp_flags(d, p)),
            evidence=best,
            note=_note(d, cause, None, None),
            **common,
        )
    cutoff = class_cutoff(thresholds, target)
    gap = cutoff - best.score
    need = d.trigger_needed(cutoff)
    cause = _why_low(d, cutoff, background, best)
    if 0.0 < gap <= p.near_margin:
        flags.append("near_threshold")
    return Diagnosis(
        kind="missed",
        cause=cause,
        target=target,
        gap=gap,
        trigger_needed=need,
        flags=tuple(flags + _decomp_flags(d, p)),
        evidence=best,
        note=_note(d, cause, gap, need),
        **common,
    )


def diagnose_alert(
    *,
    case: str,
    hazard: HazardType,
    score: float,
    level: str,
    factors: Mapping[str, Any] | None,
    thresholds: HazardThresholds,
    params: DiagnosisParams | None = None,
    factors_score: float | None = None,
    when: datetime | None = None,
    place: str | None = None,
    cell: str | None = None,
) -> Diagnosis:
    """Un'allerta senza un evento noto nel suo comune: cosa l'ha spinta.

    ``factors_score`` è il punteggio della riga da cui vengono i ``factors``:
    con la scrittura sparsa può essere di qualche ora prima dell'allerta, e la
    ricostruzione si controlla contro di lui; lo scarto dall'allerta è il flag
    ``stale_factors``.
    """
    p = params or DiagnosisParams()
    row_score = score if factors_score is None else factors_score
    d = decompose(hazard, factors, row_score, thresholds, p) if factors is not None else None
    cause = why_high(d, p)
    flags = _decomp_flags(d, p)
    if d is not None and abs(row_score - score) > p.reconstruction_tolerance:
        flags.append("stale_factors")
    margin = score - class_cutoff(thresholds, level) if level in CLASS_ORDER else None
    if margin is not None and 0.0 <= margin <= p.near_margin:
        flags.append("near_threshold")
    return Diagnosis(
        case=case,
        hazard=hazard,
        kind="alert_without_event",
        cause=cause,
        when=when,
        place=place,
        target=level,
        gap=None if margin is None else -margin,
        flags=tuple(flags),
        evidence=Evidence(
            source="alert",
            at=when.isoformat() if when else None,
            cell=cell,
            score=score,
            cls=level,
            decomposition=d,
        ),
        note=_note(d, cause, None, None),
    )


def tally(diagnoses: Iterable[Diagnosis]) -> Counter[tuple[str, str, str]]:
    """Conteggi per (tipo, pericolo, causa)."""
    return Counter((x.kind, x.hazard.value, x.cause.value) for x in diagnoses)


def as_record(x: Diagnosis) -> dict[str, Any]:
    """Il dossier di un caso, serializzabile: lo schema del JSON del report."""
    ev = x.evidence
    d = ev.decomposition if ev is not None else None
    return {
        "case": x.case,
        "hazard": x.hazard.value,
        "kind": x.kind,
        "cause": x.cause.value,
        "cause_it": CAUSE_LABELS_IT[x.cause],
        "when": x.when.isoformat() if x.when else None,
        "place": x.place,
        "region": x.region,
        "esito": x.esito,
        "background": x.background,
        "forecast_max": x.forecast_max,
        "target": x.target,
        "gap": x.gap,
        "trigger_needed": x.trigger_needed,
        "flags": list(x.flags),
        "note": x.note,
        "evidence": None
        if ev is None
        else {
            "source": ev.source,
            "at": ev.at,
            "cell": ev.cell,
            "score": ev.score,
            "class": ev.cls,
            "horizon_h": ev.horizon_h,
            "decomposition": None
            if d is None
            else {
                "reconstructed": d.reconstructed,
                "residual": d.residual,
                "trigger_name": d.trigger_name,
                "trigger": d.trigger,
                "predisposition": d.predisposition,
                "static_part": d.static_part,
                "trigger_part": d.trigger_part,
                "other_part": d.other_part,
                "ceiling": d.ceiling,
                "capped": d.capped,
                "trigger_fallback": d.trigger_fallback,
                "measured": d.measured,
                "mapped": d.mapped,
                "missing_signals": list(d.missing_signals),
                "signals": d.signals,
            },
        },
    }


__all__ = [
    "CAUSE_LABELS_IT",
    "CLASS_ORDER",
    "Cause",
    "Decomposition",
    "Diagnosis",
    "DiagnosisParams",
    "Evidence",
    "as_record",
    "class_cutoff",
    "decompose",
    "diagnose_alert",
    "diagnose_event",
    "tally",
    "target_class",
    "why_high",
]
