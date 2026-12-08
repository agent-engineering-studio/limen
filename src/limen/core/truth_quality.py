"""Indipendenza e qualità della verità del laboratorio (#874). Puro.

Due domande sul catalogo degli eventi veri (#825), con le risposte in
``config/truth_quality.yaml``:

* **la verità è indipendente da ciò che misura?** Una fonte su cui il motore è
  stato tarato non è fuori campione sulle date e regioni del fit.
  :func:`independence_audit` conta, per pericolo e periodo, quanti episodi
  restano se si tolgono quelle segnalazioni; ``LIMEN_TRUTH_INDEPENDENT_ONLY=1``
  le toglie davvero dal catalogo che leggono benchmark e ricerca;
* **quanto vale una riga?** :func:`event_quality` dà un intero da precisione
  dell'ora e del luogo, fonti che confermano, ente o stampa;
  ``LIMEN_TRUTH_MIN_QUALITY=N`` tiene solo gli eventi da N in su.

Con i due filtri spenti e senza correzioni :func:`build_catalogue` è
esattamente ``episodi(deduplica(...))``: stesso catalogo, stessa impronta.
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.catalogo_verita import (
    Configurazione,
    Evento,
    Segnalazione,
    deduplica,
    episodi,
)
from limen.core.event_corrections import (
    Correction,
    CorrectionReport,
    corrected_events,
    event_id,
    independence_overrides,
    report_id,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType

log = get_logger(__name__)

SourceKind = Literal["authority", "curated", "press"]

ENV_INDEPENDENT_ONLY = "LIMEN_TRUTH_INDEPENDENT_ONLY"
ENV_MIN_QUALITY = "LIMEN_TRUTH_MIN_QUALITY"

_PERIODS = ("calibrazione", "prova", "esercizio", "escluso")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CalibrationUse(_Strict):
    """Che cosa del motore è stato stimato su una fonte, dove e quando."""

    hazard: HazardType
    yaml: str
    keys: tuple[str, ...] = Field(min_length=1)
    #: ``None``: gli anni del fit non sono scritti, la fonte è contaminata sempre.
    period: tuple[date, date] | None = None
    #: Vuoto: tutta Italia.
    regions: tuple[str, ...] = ()
    reference: str

    def covers(self, hazard: HazardType, day: date, region: str) -> bool:
        if hazard is not self.hazard:
            return False
        if self.period is not None and not (self.period[0] <= day <= self.period[1]):
            return False
        return not self.regions or region in self.regions


class Points(_Strict):
    time: dict[str, int]
    place: dict[str, int]
    kind: dict[SourceKind, int]
    extra_outlet: int = Field(ge=0)
    max_outlet_points: int = Field(ge=0)


class TruthQuality(_Strict):
    version: int = Field(ge=1)
    calibration_use: dict[str, tuple[CalibrationUse, ...]]
    source_kind: dict[str, SourceKind]
    points: Points

    @model_validator(mode="after")
    def _periods_ordered(self) -> TruthQuality:
        for name, uses in self.calibration_use.items():
            for u in uses:
                if u.period is not None and u.period[0] > u.period[1]:
                    raise ValueError(f"{name}: periodo di taratura con inizio dopo la fine")
        return self

    def max_score(self) -> int:
        return (
            max(self.points.time.values(), default=0)
            + max(self.points.place.values(), default=0)
            + max(self.points.kind.values(), default=0)
            + self.points.max_outlet_points
        )


def load_truth_quality(text: str) -> TruthQuality:
    return TruthQuality.model_validate(yaml.safe_load(text))


@cache
def truth_quality() -> TruthQuality:
    text = resources.files("limen.config").joinpath("truth_quality.yaml").read_text("utf-8")
    return load_truth_quality(text)


# --- indipendenza ----------------------------------------------------------


def tainting_uses(
    source: str, hazard: HazardType, day: date, region: str, tq: TruthQuality
) -> list[CalibrationUse]:
    """Le tarature del motore che rendono ``source`` non indipendente lì e allora."""
    return [u for u in tq.calibration_use.get(source, ()) if u.covers(hazard, day, region)]


def independent_source(
    source: str,
    hazard: HazardType,
    day: date,
    region: str,
    cfg: Configurazione,
    tq: TruthQuality,
) -> bool:
    """Vero se la fonte non è servita a tarare il motore lì e allora.

    Una fonte scelta guardando le previsioni (``indipendente_da_limen: false``)
    non è indipendente su nessuna data."""
    fonte = cfg.fonti.get(source)
    if fonte is not None and not fonte.indipendente_da_limen:
        return False
    return not tainting_uses(source, hazard, day, region, tq)


def independent_reports(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    tq: TruthQuality,
    corrections: Sequence[Correction] = (),
) -> list[Segnalazione]:
    """Le sole segnalazioni da fonti indipendenti dalla taratura.

    Una correzione ``independent`` (#884) vale per tutte le segnalazioni del
    gruppo di doppioni del suo evento: vero tiene anche quelle tarate, falso
    toglie anche quelle pulite."""
    overrides = independence_overrides(reports, cfg, corrections)
    out: list[Segnalazione] = []
    for r in reports:
        forced = overrides.get((r.hazard, report_id(r)))
        if forced is None:
            forced = independent_source(r.fonte, r.hazard, r.quando.date(), r.regione, cfg, tq)
        if forced:
            out.append(r)
    return out


def independent_event(
    e: Evento, cfg: Configurazione, tq: TruthQuality, override: bool | None = None
) -> bool:
    """Vero se almeno una fonte dell'evento è indipendente: senza le fonti
    tarate l'evento resterebbe nel catalogo. ``override`` è la correzione
    ``independent`` dell'evento, se c'è."""
    if override is not None:
        return override
    day = e.quando.date()
    return any(independent_source(f, e.hazard, day, e.regione, cfg, tq) for f in e.fonti)


# --- qualità ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReportOrigin:
    """Testate distinte e presenza di un ente, per la segnalazione tenuta."""

    outlets: int
    authority: bool


def origins(reports: Iterable[Segnalazione]) -> dict[tuple[str, str], ReportOrigin]:
    return {(r.fonte, r.chiave): ReportOrigin(r.outlets, r.authority) for r in reports}


def event_quality(
    e: Evento, origin_by_key: Mapping[tuple[str, str], ReportOrigin], tq: TruthQuality
) -> int:
    """Il punteggio di qualità di un evento: ora + luogo + tipo di fonte + conferme."""
    p = tq.points
    kept = origin_by_key.get((e.fonte, e.chiave), ReportOrigin(1, False))
    kinds = {tq.source_kind.get(f, "press") for f in e.fonti}
    if kept.authority:
        kinds.add("authority")
    kind_points = max((p.kind.get(k, 0) for k in kinds), default=0)
    confirmations = len(e.fonti) - 1 + max(kept.outlets, 1)
    outlet_points = min(p.max_outlet_points, p.extra_outlet * max(confirmations - 1, 0))
    return (
        p.time.get(e.precisione_ora or "", 0)
        + p.place.get(e.precisione_luogo or "", 0)
        + kind_points
        + outlet_points
    )


# --- filtri ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TruthFilters:
    """I due filtri sulla verità; entrambi spenti di default."""

    independent_only: bool = False
    min_quality: int | None = None

    @property
    def active(self) -> bool:
        return self.independent_only or self.min_quality is not None

    def as_dict(self) -> dict[str, bool | int | None]:
        return {"independent_only": self.independent_only, "min_quality": self.min_quality}

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> TruthFilters:
        src = os.environ if env is None else env
        only = src.get(ENV_INDEPENDENT_ONLY, "").strip() == "1"
        raw = src.get(ENV_MIN_QUALITY, "").strip()
        return cls(independent_only=only, min_quality=int(raw) if raw else None)


@dataclass(frozen=True, slots=True)
class CorrectedCatalogue:
    """Il catalogo e che fine hanno fatto le correzioni del registro."""

    events: list[Evento]
    corrections: CorrectionReport

    def summary(self, invalid: Sequence[int] = ()) -> dict[str, list[int]] | None:
        """Le correzioni per i manifest; ``None`` senza registro, perché il
        manifest resti quello di prima."""
        r = self.corrections
        if not (r.applied or r.filtered or r.orphaned or r.superseded or r.no_effect or invalid):
            return None
        return r.as_dict(invalid)


def build_catalogue_report(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    filters: TruthFilters = TruthFilters(),
    tq: TruthQuality | None = None,
    *,
    corrections: Sequence[Correction] = (),
) -> CorrectedCatalogue:
    """Il catalogo con filtri e correzioni: fonti indipendenti, poi doppioni e
    correzioni, poi qualità, poi episodi.

    La qualità si filtra prima degli episodi: un evento scartato non tiene
    insieme due perturbazioni. Le correzioni (``event_corrections``, #884)
    sono l'ultimo valore per evento e campo; senza correzioni il catalogo è
    quello di prima, con la stessa impronta."""
    if not filters.active and not corrections:
        return CorrectedCatalogue(episodi(deduplica(reports, cfg), cfg), CorrectionReport())
    kept: Sequence[Segnalazione] = reports
    if filters.independent_only:
        tq = tq or truth_quality()
        kept = independent_reports(reports, cfg, tq, corrections)
    events, report = corrected_events(
        kept, reports, cfg, corrections, independence_filter=filters.independent_only
    )
    if filters.min_quality is not None:
        tq = tq or truth_quality()
        by_key = origins(kept)
        passing = [e for e in events if event_quality(e, by_key, tq) >= filters.min_quality]
        if corrections:
            gone = {(e.hazard, event_id(e)) for e in events} - {
                (e.hazard, event_id(e)) for e in passing
            }
            report = report.dropped(gone)
        events = passing
    if report.orphaned:
        log.warning("event_corrections.orphaned", ids=list(report.orphaned))
    if report.filtered:
        log.info("event_corrections.filtered", ids=list(report.filtered))
    return CorrectedCatalogue(episodi(events, cfg), report)


def build_catalogue(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    filters: TruthFilters = TruthFilters(),
    tq: TruthQuality | None = None,
    *,
    corrections: Sequence[Correction] = (),
) -> list[Evento]:
    """Gli eventi di :func:`build_catalogue_report`."""
    return build_catalogue_report(reports, cfg, filters, tq, corrections=corrections).events


# --- audit -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceAudit:
    name: str
    hazard: str | None
    kind: SourceKind
    independent_of_limen: bool
    #: Il campo ``usata_per_tarare`` del catalogo, così com'è.
    declared_in_catalogue: str | None
    calibration_use: tuple[CalibrationUse, ...]
    #: Tarata secondo ``truth_quality.yaml`` ma senza ``usata_per_tarare``.
    undeclared_in_catalogue: bool
    events_per_period: dict[str, int]
    tainted_events_per_period: dict[str, int]


@dataclass(frozen=True, slots=True)
class PeriodAudit:
    hazard: str
    period: str
    events: int
    episodes: int
    independent_events: int
    independent_episodes: int
    #: Quota di episodi con almeno un evento da una fonte indipendente.
    independent_share: float | None
    #: Episodi che restano col filtro di qualità (``None`` senza filtro).
    episodes_min_quality: int | None
    #: Episodi con entrambi i filtri (``None`` senza filtro di qualità).
    episodes_both: int | None


@dataclass(frozen=True, slots=True)
class IndependenceAudit:
    min_quality: int | None
    max_score: int
    sources: list[SourceAudit]
    periods: list[PeriodAudit]
    #: Per pericolo, quanti eventi in prova per punteggio di qualità.
    quality_in_test: dict[str, dict[int, int]]


def _share(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def independence_audit(
    reports: Sequence[Segnalazione],
    cfg: Configurazione,
    tq: TruthQuality,
    *,
    min_quality: int | None = None,
    corrections: Sequence[Correction] = (),
) -> IndependenceAudit:
    """L'audit per fonte e per (pericolo, periodo), sul catalogo intero corretto."""
    catalogue = build_catalogue(reports, cfg, corrections=corrections)
    by_key = origins(reports)
    overrides = independence_overrides(reports, cfg, corrections)

    def _forced(e: Evento) -> bool | None:
        return overrides.get((e.hazard, event_id(e)))

    indep = {id(e): independent_event(e, cfg, tq, _forced(e)) for e in catalogue}
    score = {id(e): event_quality(e, by_key, tq) for e in catalogue}

    sources: list[SourceAudit] = []
    for name, fonte in cfg.fonti.items():
        per: dict[str, int] = defaultdict(int)
        tainted: dict[str, int] = defaultdict(int)
        for e in catalogue:
            if name not in e.fonti:
                continue
            per[e.periodo] += 1
            forced = _forced(e)
            clean = (
                forced
                if forced is not None
                else independent_source(name, e.hazard, e.quando.date(), e.regione, cfg, tq)
            )
            if not clean:
                tainted[e.periodo] += 1
        uses = tq.calibration_use.get(name, ())
        sources.append(
            SourceAudit(
                name=name,
                hazard=fonte.pericolo.value if fonte.pericolo else None,
                kind=tq.source_kind.get(name, "press"),
                independent_of_limen=fonte.indipendente_da_limen,
                declared_in_catalogue=fonte.usata_per_tarare,
                calibration_use=tuple(uses),
                undeclared_in_catalogue=bool(uses) and not fonte.usata_per_tarare,
                events_per_period={k: per[k] for k in _PERIODS if per[k]},
                tainted_events_per_period={k: tainted[k] for k in _PERIODS if tainted[k]},
            )
        )

    filtered_q: list[Evento] | None = None
    filtered_both: list[Evento] | None = None
    if min_quality is not None:
        filtered_q = build_catalogue(
            reports, cfg, TruthFilters(min_quality=min_quality), tq, corrections=corrections
        )
        filtered_both = build_catalogue(
            reports,
            cfg,
            TruthFilters(independent_only=True, min_quality=min_quality),
            tq,
            corrections=corrections,
        )

    def _episodes(events: Iterable[Evento], hazard: HazardType, period: str) -> int:
        return len({e.episodio for e in events if e.hazard is hazard and e.periodo == period})

    periods: list[PeriodAudit] = []
    quality_in_test: dict[str, dict[int, int]] = {}
    for hazard in HazardType:
        mine = [e for e in catalogue if e.hazard is hazard]
        hist: dict[int, int] = defaultdict(int)
        for e in mine:
            if e.periodo == "prova":
                hist[score[id(e)]] += 1
        quality_in_test[hazard.value] = dict(sorted(hist.items()))
        for period in _PERIODS:
            here = [e for e in mine if e.periodo == period]
            if not here:
                continue
            episodes = {e.episodio for e in here}
            indep_episodes = {e.episodio for e in here if indep[id(e)]}
            periods.append(
                PeriodAudit(
                    hazard=hazard.value,
                    period=period,
                    events=len(here),
                    episodes=len(episodes),
                    independent_events=sum(1 for e in here if indep[id(e)]),
                    independent_episodes=len(indep_episodes),
                    independent_share=_share(len(indep_episodes), len(episodes)),
                    episodes_min_quality=None
                    if filtered_q is None
                    else _episodes(filtered_q, hazard, period),
                    episodes_both=None
                    if filtered_both is None
                    else _episodes(filtered_both, hazard, period),
                )
            )
    return IndependenceAudit(
        min_quality=min_quality,
        max_score=tq.max_score(),
        sources=sources,
        periods=periods,
        quality_in_test=quality_in_test,
    )


_NAMES = {"landslide": "Frane", "flood": "Alluvioni", "wildfire": "Incendi"}


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f} %"


def _describe(u: CalibrationUse) -> str:
    when = f"{u.period[0]} → {u.period[1]}" if u.period else "anni non scritti"
    where = f", {', '.join(u.regions)}" if u.regions else ""
    return f"{', '.join(u.keys)} ({u.yaml}, {when}{where})"


def audit_json(audit: IndependenceAudit, *, catalogue_fingerprint: str) -> dict[str, Any]:
    """L'audit in JSON: le tarature come le scrive lo YAML."""
    body = asdict(audit)
    for s, raw in zip(audit.sources, body["sources"], strict=True):
        raw["calibration_use"] = [u.model_dump(mode="json") for u in s.calibration_use]
    body["quality_in_test"] = {
        h: {str(k): v for k, v in hist.items()} for h, hist in audit.quality_in_test.items()
    }
    return {"catalogue_fingerprint": catalogue_fingerprint, **body}


def audit_markdown(audit: IndependenceAudit, *, catalogue_fingerprint: str) -> str:
    """Il report dell'audit, in italiano."""
    out = [
        "# Indipendenza e qualità della verità (#874)",
        "",
        f"Catalogo: `{catalogue_fingerprint}`. Una fonte è **contaminata** dove il motore",
        "è stato tarato su di essa (chiavi, anni e regioni in `config/truth_quality.yaml`):",
        "lì una misura che la usa come verità non è fuori campione. Un episodio è",
        "**indipendente** se almeno un suo evento ha una fonte non contaminata: togliendo",
        "le fonti tarate resterebbe nel catalogo (`LIMEN_TRUTH_INDEPENDENT_ONLY=1`).",
        "",
        "## Episodi per pericolo e periodo",
        "",
    ]
    head = "| pericolo | periodo | eventi | episodi | episodi indipendenti | quota indipendente |"
    sep = "|---|---|---|---|---|---|"
    if audit.min_quality is not None:
        head += f" episodi con qualità ≥ {audit.min_quality} | con entrambi i filtri |"
        sep += "---|---|"
    out += [head, sep]
    for p in audit.periods:
        row = (
            f"| {_NAMES.get(p.hazard, p.hazard)} | {p.period} | {p.events} | {p.episodes} | "
            f"{p.independent_episodes} | {_pct(p.independent_share)} |"
        )
        if audit.min_quality is not None:
            row += f" {p.episodes_min_quality} | {p.episodes_both} |"
        out.append(row)
    out += [
        "",
        "## Fonti",
        "",
        "| fonte | pericolo | tipo | `usata_per_tarare` nel catalogo | tarature | "
        "eventi contaminati / eventi |",
        "|---|---|---|---|---|---|",
    ]
    for s in audit.sources:
        uses = "; ".join(_describe(u) for u in s.calibration_use)
        tot = sum(s.events_per_period.values())
        bad = sum(s.tainted_events_per_period.values())
        declared = s.declared_in_catalogue or (
            "**non dichiarata**" if s.undeclared_in_catalogue else "—"
        )
        out.append(
            f"| {s.name} | {s.hazard or 'alluvione, incendio'} | {s.kind} | {declared} | "
            f"{uses or '—'} | {bad} / {tot} |"
        )
    out += [
        "",
        f"## Qualità degli eventi in prova (0 → {audit.max_score})",
        "",
        "Ora (T1-T3) + luogo (P1-P100) + tipo di fonte (ente, inventario, stampa) +",
        "conferme da fonti o testate indipendenti, coi punti di `truth_quality.yaml`.",
        "",
    ]
    for hazard, hist in audit.quality_in_test.items():
        dist = ", ".join(f"{k}: {v}" for k, v in hist.items()) or "nessun evento"
        out.append(f"- {_NAMES.get(hazard, hazard)}: {dist}.")
    out += [
        "",
        "L'audit misura la verità e basta: non cambia il catalogo, le soglie o il punteggio.",
        "",
    ]
    return "\n".join(out)


__all__ = [
    "ENV_INDEPENDENT_ONLY",
    "ENV_MIN_QUALITY",
    "CalibrationUse",
    "CorrectedCatalogue",
    "IndependenceAudit",
    "PeriodAudit",
    "Points",
    "ReportOrigin",
    "SourceAudit",
    "SourceKind",
    "TruthFilters",
    "TruthQuality",
    "audit_json",
    "audit_markdown",
    "build_catalogue",
    "build_catalogue_report",
    "event_quality",
    "independence_audit",
    "independent_event",
    "independent_reports",
    "independent_source",
    "load_truth_quality",
    "origins",
    "tainting_uses",
    "truth_quality",
]
