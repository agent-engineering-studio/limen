"""La qualità delle evidenze satellitari (#830). Puro: niente DB, niente rete.

Un'evidenza satellitare — un'area allagata EMS, un perimetro EFFIS, un hotspot
FIRMS, una deformazione EGMS — non vale come un'altra: un'immagine di una
settimana dopo l'evento, un sensore ottico sotto le nubi, un pixel più grande
della cella dicono meno di un radar a 3 m del giorno dopo. Qui ognuna riceve un
record di qualità con le regole e i pesi di ``config/eo_quality.yaml``.

È metadato del metro: non entra nel punteggio, in una soglia, in un'allerta,
né nel catalogo degli eventi veri (righe e impronta restano quelle). Il
catalogo lo scrive accanto solo con ``LIMEN_TRUTH_EO_QUALITY=1``; ``limen
eo-quality-report`` lo usa per dividere recall e AUC per qualità e sensore.
"""

from __future__ import annotations

import csv
import gzip
import io
import math
import os
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.benchmark import (
    EsitoEvento,
    EventoVero,
    Protocollo,
    giorno_italiano,
    pr_auc,
    recall_a_cluster,
)
from limen.core.catalogo_verita import (
    Configurazione,
    Evento,
    Segnalazione,
    fondi,
    gruppi_doppioni,
)
from limen.core.models.hazard import HazardType

SensorType = Literal["sar", "optical", "thermal"]
QualityClass = Literal["high", "medium", "low"]
Confidence = Literal["low", "nominal", "high"]
EoSource = Literal["ems", "effis", "firms", "egms"]
EO_SOURCES: tuple[EoSource, ...] = ("ems", "effis", "firms", "egms")

#: Il nome della variabile che accende il file di qualità accanto al catalogo.
CATALOGUE_FLAG = "LIMEN_TRUTH_EO_QUALITY"
#: La classe di un evento senza nessuna evidenza satellitare.
NO_EO = "no_eo"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SensorRule(_Strict):
    match: str = Field(min_length=1)
    type: SensorType
    resolution_m: float = Field(gt=0)


class SourceDefaults(_Strict):
    description: str
    sensor: str | None = None
    sensor_type: SensorType | None = None
    resolution_m: float | None = Field(default=None, gt=0)
    min_area_ha: float | None = Field(default=None, ge=0)


class ModisConfidence(_Strict):
    nominal_from: float
    high_from: float

    @model_validator(mode="after")
    def _ordered(self) -> ModisConfidence:
        if self.nominal_from > self.high_from:
            raise ValueError("firms_modis_confidence: nominal_from oltre high_from")
        return self


Steps = tuple[tuple[float, int], ...]


def _ascending(steps: Steps, name: str) -> None:
    limits = [s[0] for s in steps]
    if limits != sorted(limits):
        raise ValueError(f"points.{name}: limiti non in ordine crescente")


class Points(_Strict):
    lag_hours: Steps
    lag_unknown: int = Field(ge=0)
    pre_event_tolerance_hours: float = Field(ge=0)
    resolution_ratio: Steps
    resolution_unknown: int = Field(ge=0)
    cloud_cover: Steps
    cloud_unknown: int = Field(ge=0)
    cloud_not_applicable: int = Field(ge=0)
    coverage: Steps
    coverage_unknown: int = Field(ge=0)
    per_corroboration: int = Field(ge=0)
    max_corroboration: int = Field(ge=0)

    @model_validator(mode="after")
    def _steps_ordered(self) -> Points:
        _ascending(self.lag_hours, "lag_hours")
        _ascending(self.resolution_ratio, "resolution_ratio")
        _ascending(self.cloud_cover, "cloud_cover")
        # La copertura conta al contrario (≥ soglia): dalla più alta.
        limits = [s[0] for s in self.coverage]
        if limits != sorted(limits, reverse=True):
            raise ValueError("points.coverage: soglie non in ordine decrescente")
        return self


class Classes(_Strict):
    high: int = Field(ge=0)
    medium: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Classes:
        if self.medium > self.high:
            raise ValueError("classes: medium sopra high")
        return self


class BiasWhen(_Strict):
    hazard: HazardType | None = None
    source: EoSource | None = None
    sensor_type: SensorType | Literal["mixed"] | None = None
    same_image_s1: bool | None = None
    confidence: Confidence | None = None
    verdict: str | None = None
    small_area: bool | None = None


class Bias(_Strict):
    name: str = Field(min_length=1)
    when: BiasWhen
    penalty: int = Field(ge=0)
    note: str


class EoQualityConfig(_Strict):
    version: int = Field(ge=1)
    cell_size_m: float = Field(gt=0)
    sensors: tuple[SensorRule, ...]
    sensor_types: dict[str, SensorType]
    resolution_classes: dict[str, float]
    sources: dict[EoSource, SourceDefaults]
    firms_modis_confidence: ModisConfidence
    points: Points
    classes: Classes
    biases: tuple[Bias, ...]
    atlas_sources: dict[EoSource, tuple[str, ...]]

    @model_validator(mode="after")
    def _unique_bias_names(self) -> EoQualityConfig:
        names = [b.name for b in self.biases]
        if len(names) != len(set(names)):
            raise ValueError("biases: nomi ripetuti")
        return self

    def max_score(self) -> int:
        p = self.points
        return (
            max((s[1] for s in p.lag_hours), default=0)
            + max((s[1] for s in p.resolution_ratio), default=0)
            + max(p.cloud_not_applicable, *(s[1] for s in p.cloud_cover))
            + max((s[1] for s in p.coverage), default=0)
            + p.max_corroboration
        )


def load_eo_quality(text: str) -> EoQualityConfig:
    return EoQualityConfig.model_validate(yaml.safe_load(text))


def config_text() -> str:
    return resources.files("limen.config").joinpath("eo_quality.yaml").read_text("utf-8")


@cache
def eo_quality_config() -> EoQualityConfig:
    return load_eo_quality(config_text())


@dataclass(frozen=True, slots=True)
class EoObservation:
    """Ciò che una fonte dice di un'evidenza; ``None`` = non lo dice."""

    source: EoSource
    hazard: HazardType
    event_time: datetime | None = None
    acquisition_time: datetime | None = None
    #: I nomi dei sensori (per EMS, quelli di ``made_from``).
    sensors: tuple[str, ...] = ()
    #: I tipi come li scrive la fonte (``sensorType`` di Rapid Mapping).
    sensor_types: tuple[str, ...] = ()
    resolution_classes: tuple[str, ...] = ()
    resolution_m: float | None = None
    cloud_cover: float | None = None
    coverage: float | None = None
    confidence: str | None = None
    area_ha: float | None = None
    #: Il verdetto del vaglio radar EMS (``coherent``, ``to check``, …).
    verdict: str | None = None
    #: Mappa EMS disegnata sul Sentinel-1, quando ``made_from`` manca ma il
    #: vaglio radar l'ha già detto (``ems_verdetti.independent = false``).
    same_image_s1: bool | None = None
    corroborations: int = 0
    detection_method: str | None = None


@dataclass(frozen=True, slots=True)
class EoQuality:
    """Il record di qualità di un'evidenza: ogni ingrediente e il totale."""

    source: EoSource
    sensor: str | None
    sensor_type: str | None
    same_image_s1: bool | None
    lag_hours: float | None
    cloud_cover: float | None
    coverage: float | None
    resolution_m: float | None
    resolution_ratio: float | None
    confidence: Confidence | None
    flags: tuple[str, ...]
    score: int
    max_score: int
    quality_class: QualityClass


def _steps_le(value: float, steps: Steps) -> int:
    for limit, pts in steps:
        if value <= limit:
            return pts
    return 0


def _steps_ge(value: float, steps: Steps) -> int:
    for limit, pts in steps:
        if value >= limit:
            return pts
    return 0


def _sensor_rule(name: str, cfg: EoQualityConfig) -> SensorRule | None:
    low = name.lower()
    return next((r for r in cfg.sensors if r.match in low), None)


def sensor_types(obs: EoObservation, cfg: EoQualityConfig) -> set[SensorType]:
    """I tipi di sensore dell'evidenza: dichiarati, poi dal nome, poi dalla fonte."""
    out: set[SensorType] = set()
    for t in obs.sensor_types:
        mapped = cfg.sensor_types.get(t.strip().lower())
        if mapped is not None:
            out.add(mapped)
    for name in obs.sensors:
        rule = _sensor_rule(name, cfg)
        if rule is not None:
            out.add(rule.type)
    if not out and obs.same_image_s1:
        out.add("sar")
    if not out:
        default = cfg.sources[obs.source].sensor_type
        if default is not None:
            out.add(default)
    return out


def resolution_m(obs: EoObservation, cfg: EoQualityConfig) -> float | None:
    """La risoluzione nell'ordine di fiducia: dichiarata, per classe EMS (dice il
    prodotto), per sensore (il nominale), della fonte. Fra più immagini dello
    stesso livello la più fine: un prodotto fuso è tracciato sulla migliore."""
    if obs.resolution_m is not None:
        return obs.resolution_m
    by_class = [
        cfg.resolution_classes[c] for c in obs.resolution_classes if c in cfg.resolution_classes
    ]
    if by_class:
        return min(by_class)
    by_sensor = [r.resolution_m for n in obs.sensors if (r := _sensor_rule(n, cfg)) is not None]
    if by_sensor:
        return min(by_sensor)
    return cfg.sources[obs.source].resolution_m


def firms_confidence(value: str | None, cfg: EoQualityConfig) -> Confidence | None:
    """VIIRS ``l``/``n``/``h``, MODIS 0-100: la classe comune, o ``None``."""
    if value is None or not value.strip():
        return None
    v = value.strip().lower()
    if v in ("l", "low"):
        return "low"
    if v in ("n", "nominal"):
        return "nominal"
    if v in ("h", "high"):
        return "high"
    try:
        n = float(v)
    except ValueError:
        return None
    if not math.isfinite(n):
        return None
    m = cfg.firms_modis_confidence
    if n >= m.high_from:
        return "high"
    return "nominal" if n >= m.nominal_from else "low"


def same_image_s1(obs: EoObservation) -> bool | None:
    """Vero se fra i sensori c'è il Sentinel-1 (la regola di copernicus-ems)."""
    if obs.sensors:
        return any("sentinel-1" in s.lower() for s in obs.sensors)
    return obs.same_image_s1


def _matches(w: BiasWhen, facts: Mapping[str, Any]) -> bool:
    for key, expected in w.model_dump(exclude_none=True).items():
        if facts.get(key) != expected:
            return False
    return True


def _class(score: int, cfg: EoQualityConfig) -> QualityClass:
    if score >= cfg.classes.high:
        return "high"
    return "medium" if score >= cfg.classes.medium else "low"


def assess(obs: EoObservation, cfg: EoQualityConfig) -> EoQuality:
    """Pure: il record di qualità di un'evidenza."""
    p = cfg.points
    defaults = cfg.sources[obs.source]
    flags: list[str] = []
    types = sensor_types(obs, cfg)
    s_type: str | None = None if not types else (next(iter(types)) if len(types) == 1 else "mixed")

    lag: float | None = None
    if obs.event_time is not None and obs.acquisition_time is not None:
        lag = (obs.acquisition_time - obs.event_time).total_seconds() / 3600.0
    if lag is None:
        pts_lag = p.lag_unknown
    elif lag < -p.pre_event_tolerance_hours:
        pts_lag = 0
        flags.append("acquired_before_event")
    else:
        pts_lag = _steps_le(max(lag, 0.0), p.lag_hours)

    res = resolution_m(obs, cfg)
    ratio = None if res is None else res / cfg.cell_size_m
    pts_res = p.resolution_unknown if ratio is None else _steps_le(ratio, p.resolution_ratio)
    if ratio is not None and ratio > 1.0:
        flags.append("coarser_than_cell")

    if types and "optical" not in types:
        pts_cloud = p.cloud_not_applicable
    elif obs.cloud_cover is None:
        pts_cloud = p.cloud_unknown
    else:
        pts_cloud = _steps_le(obs.cloud_cover, p.cloud_cover)

    pts_cov = p.coverage_unknown if obs.coverage is None else _steps_ge(obs.coverage, p.coverage)
    pts_corr = min(obs.corroborations * p.per_corroboration, p.max_corroboration)

    conf = firms_confidence(obs.confidence, cfg) if obs.source == "firms" else None
    s1 = same_image_s1(obs)
    small = (
        obs.area_ha < defaults.min_area_ha
        if obs.area_ha is not None and defaults.min_area_ha is not None
        else None
    )
    facts: dict[str, Any] = {
        "hazard": obs.hazard,
        "source": obs.source,
        "sensor_type": s_type,
        "same_image_s1": s1,
        "confidence": conf,
        "verdict": obs.verdict,
        "small_area": small,
    }
    penalty = 0
    for b in cfg.biases:
        if _matches(b.when, facts):
            penalty += b.penalty
            flags.append(b.name)

    score = max(pts_lag + pts_res + pts_cloud + pts_cov + pts_corr - penalty, 0)
    sensor = ", ".join(sorted(set(obs.sensors))) if obs.sensors else defaults.sensor
    return EoQuality(
        source=obs.source,
        sensor=sensor or None,
        sensor_type=s_type,
        same_image_s1=s1,
        lag_hours=None if lag is None else round(lag, 1),
        cloud_cover=obs.cloud_cover,
        coverage=obs.coverage,
        resolution_m=res,
        resolution_ratio=None if ratio is None else round(ratio, 4),
        confidence=conf,
        flags=tuple(flags),
        score=score,
        max_score=cfg.max_score(),
        quality_class=_class(score, cfg),
    )


def best(qualities: Iterable[EoQuality]) -> EoQuality | None:
    """La migliore (punteggio, poi fonte e sensore per stabilità), o ``None``."""
    return max(
        qualities,
        key=lambda q: (q.score, q.source, q.sensor or "", q.lag_hours or 0.0),
        default=None,
    )


# --- Le fonti, da righe già lette --------------------------------------------


def ems_made_from(attributes: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """Le immagini di un prodotto EMS da ``flood_events.attributes['made_from']``."""
    raw = (attributes or {}).get("made_from") or []
    return [m for m in raw if isinstance(m, Mapping)]


def ems_observation(
    *,
    event_time: datetime | None,
    observed_time: datetime | None,
    made_from: Sequence[Mapping[str, Any]],
    verdict: str | None = None,
    independent: bool | None = None,
    detection_method: str | None = None,
) -> EoObservation:
    """Un'area allagata EMS. ``independent`` è quello di ``ems_verdetti``: falso =
    mappa tracciata sul Sentinel-1, l'unica traccia del sensore quando
    ``made_from`` non è stato letto."""
    return EoObservation(
        source="ems",
        hazard=HazardType.FLOOD,
        event_time=event_time,
        acquisition_time=observed_time,
        sensors=tuple(str(m["sensor"]) for m in made_from if m.get("sensor")),
        sensor_types=tuple(str(m["sensor_type"]) for m in made_from if m.get("sensor_type")),
        resolution_classes=tuple(
            str(m["resolution_class"]) for m in made_from if m.get("resolution_class")
        ),
        verdict=verdict,
        same_image_s1=None if independent is None else not independent,
        detection_method=detection_method,
    )


def effis_observation(*, area_ha: float | None, firms_hotspots: int | None) -> EoObservation:
    """Un perimetro EFFIS: la data è quella del rilevamento, quindi il ritardo
    dall'evento non si sa; gli hotspot FIRMS dentro il perimetro sono una
    conferma da un altro sensore."""
    return EoObservation(
        source="effis",
        hazard=HazardType.WILDFIRE,
        area_ha=area_ha,
        corroborations=1 if firms_hotspots else 0,
    )


def firms_observation(
    *,
    satellite: str | None,
    instrument: str | None,
    confidence: str | None,
    acquired_at: datetime,
    event_time: datetime | None = None,
) -> EoObservation:
    names = tuple(n for n in (instrument, satellite) if n)
    return EoObservation(
        source="firms",
        hazard=HazardType.WILDFIRE,
        event_time=event_time,
        acquisition_time=acquired_at,
        sensors=names,
        confidence=confidence,
    )


def egms_observation(
    *,
    scatterers: int,
    period_end: date | None,
    event_time: datetime | None,
    expected_scatterers: int,
) -> EoObservation:
    """Una cella EGMS: la copertura è la quota dei punti di misura attesi in una
    cella (``expected_scatterers``, dal chiamante); l'ultima acquisizione della
    serie è la sua fine."""
    coverage = min(scatterers / expected_scatterers, 1.0) if expected_scatterers > 0 else None
    acquired = (
        datetime.combine(period_end, datetime.min.time(), tzinfo=event_time.tzinfo)
        if period_end is not None and event_time is not None
        else None
    )
    return EoObservation(
        source="egms",
        hazard=HazardType.LANDSLIDE,
        event_time=event_time,
        acquisition_time=acquired,
        coverage=coverage,
    )


# --- Il catalogo degli eventi veri --------------------------------------------


@dataclass(frozen=True, slots=True)
class EventEvidence:
    """La qualità EO di un evento del catalogo: la migliore delle sue evidenze."""

    hazard: HazardType
    fonte: str
    chiave: str
    observations: int
    quality: EoQuality
    sources: tuple[str, ...] = field(default=())


def event_key(e: Evento) -> tuple[str, str, str]:
    """L'identità di una riga del catalogo: pericolo e segnalazione tenuta."""
    return (e.hazard.value, e.fonte, e.chiave)


def catalogue_evidence(
    segnalazioni: Sequence[Segnalazione],
    cfg: Configurazione,
    observations: Mapping[tuple[str, str], EoObservation],
    eo_cfg: EoQualityConfig,
) -> dict[tuple[str, str, str], EventEvidence]:
    """Per ogni evento con almeno un'evidenza satellitare, la sua qualità.

    Gli eventi sono quelli di :func:`~limen.core.catalogo_verita.deduplica`,
    dagli stessi gruppi: un'area EMS fusa in una riga di cronaca resta
    l'evidenza di quell'evento. ``observations`` è indicizzato per
    ``(fonte, chiave)`` della segnalazione.
    """
    out: dict[tuple[str, str, str], EventEvidence] = {}
    for group in gruppi_doppioni(segnalazioni, cfg):
        qs = [assess(o, eo_cfg) for s in group if (o := observations.get((s.fonte, s.chiave)))]
        top = best(qs)
        if top is None:
            continue
        kept = fondi(group, cfg)
        out[event_key(kept)] = EventEvidence(
            hazard=kept.hazard,
            fonte=kept.fonte,
            chiave=kept.chiave,
            observations=len(qs),
            quality=top,
            sources=tuple(sorted({q.source for q in qs})),
        )
    return out


SIDECAR_COLUMNS = (
    "hazard",
    "fonte",
    "chiave",
    "episodio",
    "periodo",
    "eo_sources",
    "eo_observations",
    "eo_source",
    "sensor",
    "sensor_type",
    "same_image_s1",
    "lag_hours",
    "cloud_cover",
    "coverage",
    "resolution_m",
    "resolution_ratio",
    "confidence",
    "flags",
    "score",
    "max_score",
    "quality_class",
)


def _cell(v: object) -> object:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return v


def sidecar_rows(
    eventi: Sequence[Evento], evidence: Mapping[tuple[str, str, str], EventEvidence]
) -> list[dict[str, object]]:
    """Le righe del file di qualità, nell'ordine del catalogo."""
    rows: list[dict[str, object]] = []
    for e in eventi:
        ev = evidence.get(event_key(e))
        if ev is None:
            continue
        q = ev.quality
        rows.append(
            {
                "hazard": e.hazard.value,
                "fonte": e.fonte,
                "chiave": e.chiave,
                "episodio": e.episodio,
                "periodo": e.periodo,
                "eo_sources": "|".join(ev.sources),
                "eo_observations": ev.observations,
                "eo_source": q.source,
                "sensor": q.sensor,
                "sensor_type": q.sensor_type,
                "same_image_s1": q.same_image_s1,
                "lag_hours": q.lag_hours,
                "cloud_cover": q.cloud_cover,
                "coverage": q.coverage,
                "resolution_m": q.resolution_m,
                "resolution_ratio": q.resolution_ratio,
                "confidence": q.confidence,
                "flags": "|".join(q.flags),
                "score": q.score,
                "max_score": q.max_score,
                "quality_class": q.quality_class,
            }
        )
    return rows


def sidecar_csv_gz(rows: Sequence[Mapping[str, object]]) -> bytes:
    """Pure: il file di qualità in CSV compresso, stabile byte per byte."""
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=SIDECAR_COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: _cell(r.get(k)) for k in SIDECAR_COLUMNS})
    return gzip.compress(out.getvalue().encode("utf-8"), mtime=0)


def catalogue_flag(env: Mapping[str, str] | None = None) -> bool:
    """``LIMEN_TRUTH_EO_QUALITY=1`` accende il file accanto al catalogo; altro = spento."""
    source = os.environ if env is None else env
    return source.get(CATALOGUE_FLAG, "").strip() == "1"


# --- L'atlante ------------------------------------------------------------------


def atlas_sources(fonti: Sequence[Mapping[str, Any]], cfg: EoQualityConfig) -> tuple[EoSource, ...]:
    """Le fonti satellitari fra quelle di una verifica, riconosciute dal nome."""
    found: set[EoSource] = set()
    for f in fonti:
        label = " ".join(
            str(f.get(k) or "") for k in ("ente", "testata", "fonte", "titolo")
        ).lower()
        for source, aliases in cfg.atlas_sources.items():
            if any(a in label for a in aliases):
                found.add(source)
    return tuple(s for s in EO_SOURCES if s in found)


def atlas_evidence(
    hazard: HazardType, fonti: Sequence[Mapping[str, Any]], cfg: EoQualityConfig
) -> dict[str, Any] | None:
    """Il metadato EO di un evento dell'atlante, o ``None`` senza fonti satellitari.

    Una verifica cita la fonte, non l'immagine: il record dice sensore,
    risoluzione e limiti noti della fonte; ritardo, nubi e copertura restano
    ignoti (``None``) e il punteggio lo sconta.
    """
    sources = atlas_sources(fonti, cfg)
    if not sources:
        return None
    top = best(assess(EoObservation(source=s, hazard=hazard), cfg) for s in sources)
    assert top is not None
    return {"sources": list(sources), **_quality_json(top)}


def _quality_json(q: EoQuality) -> dict[str, Any]:
    d = asdict(q)
    d["flags"] = list(q.flags)
    return d


# --- La misura stratificata ----------------------------------------------------


def stratum_of(ev: EventEvidence | None, dimension: str) -> str:
    """Il valore di un evento lungo una dimensione; ``no_eo`` senza evidenza."""
    if ev is None:
        return NO_EO
    q = ev.quality
    if dimension == "quality_class":
        return q.quality_class
    if dimension == "sensor_type":
        return q.sensor_type or "unknown"
    if dimension == "source":
        return q.source
    if dimension == "sensor":
        return q.sensor or "unknown"
    if dimension == "same_image_s1":
        return "unknown" if q.same_image_s1 is None else str(q.same_image_s1).lower()
    raise ValueError(f"dimensione sconosciuta: {dimension}")


DIMENSIONS: tuple[str, ...] = ("quality_class", "sensor_type", "source", "sensor", "same_image_s1")


def roc_auc(labels: Sequence[bool], scores: Sequence[float]) -> float | None:
    """L'area sotto la ROC (Mann-Whitney, pari = ½); ``None`` senza le due classi.

    Accanto alla PR-AUC perché non dipende dalla prevalenza: strati con pochi
    eventi hanno PR-AUC più basse solo perché sono più rari."""
    pos = sum(labels)
    neg = len(labels) - pos
    if pos == 0 or neg == 0:
        return None
    by_value: dict[float, list[int]] = defaultdict(lambda: [0, 0])
    for lab, s in zip(labels, scores, strict=True):
        by_value[s][0 if lab else 1] += 1
    wins = 0.0
    neg_below = 0
    for v in sorted(by_value):
        p, n = by_value[v]
        wins += p * (neg_below + n / 2.0)
        neg_below += n
    return wins / (pos * neg)


@dataclass(frozen=True, slots=True)
class StratumDays:
    """Le etichette comune-giorno di uno strato: positivi seguiti da un suo evento,
    negativi seguiti da nessun evento; quelli seguiti solo da altri strati escono."""

    labels: tuple[bool, ...]
    scores: tuple[float, ...]


def stratum_days(
    serie: Mapping[str, Mapping[date, float | None]],
    stratum_events: Iterable[tuple[str, date]],
    all_events: Iterable[tuple[str, date]],
    days: Iterable[date],
    window_days: int,
) -> StratumDays:
    mine: dict[str, set[date]] = defaultdict(set)
    for c, g in stratum_events:
        mine[c].add(g)
    every: dict[str, set[date]] = defaultdict(set)
    for c, g in all_events:
        every[c].add(g)
    chosen = set(days)

    def followed(index: Mapping[str, set[date]], c: str, g: date) -> bool:
        return any(g + timedelta(days=k) in index.get(c, set()) for k in range(window_days + 1))

    labels: list[bool] = []
    scores: list[float] = []
    for c, per_day in serie.items():
        for g, v in per_day.items():
            if g not in chosen or v is None:
                continue
            if followed(mine, c, g):
                labels.append(True)
            elif followed(every, c, g):
                continue
            else:
                labels.append(False)
            scores.append(v)
    return StratumDays(tuple(labels), tuple(scores))


def evidence_by_day(
    eventi: Sequence[Evento], evidence: Mapping[tuple[str, str, str], EventEvidence]
) -> dict[tuple[str, date, str], EventEvidence | None]:
    """Per ``(comune, giorno italiano, episodio)`` — la chiave degli esiti del
    benchmark — l'evidenza migliore fra gli eventi che vi cadono."""

    out: dict[tuple[str, date, str], EventEvidence | None] = {}
    for e in eventi:
        k = (e.istat, giorno_italiano(e.quando), e.episodio)
        ev = evidence.get(event_key(e))
        cur = out.get(k)
        if cur is None or (ev is not None and ev.quality.score > cur.quality.score):
            out[k] = ev
    return out


def stratified_metrics(
    esiti: Sequence[EsitoEvento],
    serie: Mapping[str, Mapping[date, float | None]],
    by_day: Mapping[tuple[str, date, str], EventEvidence | None],
    tutti: Sequence[EventoVero],
    prova: Sequence[date],
    protocol: Protocollo,
    dimension: str,
) -> dict[str, dict[str, Any]]:
    """Recall (con l'intervallo per episodio), ROC-AUC e PR-AUC per strato.

    Gli esiti sono quelli del benchmark, con la stessa soglia: lo strato non
    cambia la misura, la divide. L'AUC di uno strato mette i comuni-giorno
    seguiti da un suo evento contro quelli seguiti da nessun evento.
    """

    groups: dict[str, list[EsitoEvento]] = defaultdict(list)
    for x in esiti:
        k = (x.evento.istat, x.evento.giorno, x.evento.episodio)
        groups[stratum_of(by_day.get(k), dimension)].append(x)
    all_days = [(e.istat, e.giorno) for e in tutti]
    out: dict[str, dict[str, Any]] = {}
    for name in sorted(groups):
        mine = groups[name]
        verifiable = [x for x in mine if x.esito != "non_verificabile"]
        hit = sum(x.esito == "colto" for x in mine)
        rec = recall_a_cluster(mine, protocol)
        rec_certain = recall_a_cluster(mine, protocol, certi=True)
        days = stratum_days(
            serie,
            [(x.evento.istat, x.evento.giorno) for x in mine],
            all_days,
            prova,
            protocol.finestra_giorni,
        )
        out[name] = {
            "events": len(mine),
            "episodes": len({x.evento.episodio for x in verifiable}),
            "verifiable": len(verifiable),
            "hits": hit,
            "hits_with_lead": sum(x.certo for x in mine),
            "recall": asdict(rec),
            "recall_with_lead": asdict(rec_certain),
            "positive_days": sum(days.labels),
            "negative_days": len(days.labels) - sum(days.labels),
            "roc_auc": roc_auc(days.labels, days.scores),
            "pr_auc": pr_auc(days.labels, days.scores),
        }
    return out


def distribution(
    eventi: Sequence[Evento], evidence: Mapping[tuple[str, str, str], EventEvidence]
) -> dict[str, dict[str, dict[str, int]]]:
    """Per pericolo e periodo, quanti eventi per strato di ogni dimensione."""
    out: dict[str, dict[str, dict[str, int]]] = {}
    for dim in DIMENSIONS:
        c: Counter[tuple[str, str, str]] = Counter()
        for e in eventi:
            c[(e.hazard.value, e.periodo, stratum_of(evidence.get(event_key(e)), dim))] += 1
        per: dict[str, dict[str, int]] = defaultdict(dict)
        for (h, periodo, s), n in sorted(c.items()):
            per[f"{h}:{periodo}"][s] = n
        out[dim] = dict(per)
    return out


__all__ = [
    "CATALOGUE_FLAG",
    "DIMENSIONS",
    "EO_SOURCES",
    "NO_EO",
    "SIDECAR_COLUMNS",
    "EoObservation",
    "EoQuality",
    "EoQualityConfig",
    "EventEvidence",
    "StratumDays",
    "assess",
    "atlas_evidence",
    "atlas_sources",
    "best",
    "catalogue_evidence",
    "catalogue_flag",
    "config_text",
    "distribution",
    "effis_observation",
    "egms_observation",
    "ems_made_from",
    "ems_observation",
    "eo_quality_config",
    "event_key",
    "firms_confidence",
    "firms_observation",
    "load_eo_quality",
    "resolution_m",
    "roc_auc",
    "same_image_s1",
    "sensor_types",
    "sidecar_csv_gz",
    "sidecar_rows",
    "stratum_days",
    "stratum_of",
]
