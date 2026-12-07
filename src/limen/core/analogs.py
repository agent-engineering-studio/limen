"""La memoria degli eventi (#829): gli analoghi storici, senza leakage. Puro.

Data una domanda (un comune o una cella, un pericolo, un istante) restituisce i
K episodi verificati del catalogo della #825 più simili per luogo, regione,
stagione, firma d'innesco disponibile allora e predisposizione del terreno.

Le regole contro il leakage, tutte qui e tutte provate dai test:

* un evento è candidato solo se è **strettamente** anteriore a
  ``istante - embargo`` (``embargo_hours`` del pericolo);
* un episodio con anche un solo evento a ``istante - embargo`` o dopo esce
  **per intero**: è quello della domanda, o è ancora in corso, e i suoi eventi
  anteriori sono la stessa perturbazione vista prima;
* gli episodi indicati da chi chiama (``exclude_episodes``) escono per intero;
* per una chiamata di calibrazione restano solo gli episodi del periodo di
  calibrazione: la prova congelata non si guarda.

Gli analoghi sono un consiglio: non entrano in nessun punteggio, e la loro
vicinanza non dice che cosa ha causato un evento.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.catalogo_verita import Evento
from limen.core.models.hazard import HazardType

Purpose = Literal["calibration", "test", "operational"]
StaticSource = Literal["s_static", "flood_hazard_norm", "fuel"]
Term = Literal["distance", "region", "season", "rain", "antecedent", "fwi", "static"]

#: Mezzo anno di calendario: la distanza stagionale massima fra due giorni.
_MEZZO_ANNO = 365.25 / 2


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Weights(_Rigido):
    distance: float = Field(ge=0)
    region: float = Field(ge=0)
    season: float = Field(ge=0)
    rain: float = Field(ge=0)
    antecedent: float = Field(ge=0)
    fwi: float = Field(ge=0)
    static: float = Field(ge=0)

    @model_validator(mode="after")
    def _almeno_un_peso(self) -> Self:
        if sum(self.as_dict().values()) <= 0:
            raise ValueError("almeno un peso deve essere positivo")
        return self

    def as_dict(self) -> dict[Term, float]:
        return {
            "distance": self.distance,
            "region": self.region,
            "season": self.season,
            "rain": self.rain,
            "antecedent": self.antecedent,
            "fwi": self.fwi,
            "static": self.static,
        }


class Scales(_Rigido):
    distance_km: float = Field(gt=0)
    rain_mm: float = Field(gt=0)
    antecedent_mm: float = Field(gt=0)
    fwi: float = Field(gt=0)
    static: float = Field(gt=0)


class HazardAnalogs(_Rigido):
    embargo_hours: float = Field(ge=0)
    max_distance_km: float = Field(gt=0)
    static: StaticSource
    weights: Weights
    scales: Scales


class TriggerWindow(_Rigido):
    reading_hour_utc: int = Field(ge=0, le=23)
    accumulation_days: int = Field(ge=1)
    antecedent_days: int = Field(ge=0)


class AnalogsConfig(_Rigido):
    version: str
    k_default: int = Field(ge=1)
    pool: int = Field(ge=1)
    min_weight_coverage: float = Field(ge=0, le=1)
    trigger: TriggerWindow
    hazards: dict[HazardType, HazardAnalogs]


def read_config(testo: str) -> AnalogsConfig:
    return AnalogsConfig.model_validate(yaml.safe_load(testo))


@cache
def config() -> AnalogsConfig:
    testo = resources.files("limen.config").joinpath("analogs.yaml").read_text("utf-8")
    return read_config(testo)


@dataclass(frozen=True, slots=True)
class Place:
    """Dove sta la domanda o un evento: coordinate in EPSG:3035, regione, terreno."""

    region: str
    x_m: float
    y_m: float
    lon: float
    lat: float
    static: float | None
    istat: str | None = None


@dataclass(frozen=True, slots=True)
class Signature:
    """La firma d'innesco nota a un istante; ``None`` = non archiviata, non zero."""

    rain_mm: float | None = None
    antecedent_mm: float | None = None
    fwi: float | None = None


@dataclass(frozen=True, slots=True)
class Query:
    hazard: HazardType
    at: datetime
    place: Place
    signature: Signature


@dataclass(slots=True)
class Exclusions:
    """Quanti eventi ogni regola ha tolto, per dire che le regole hanno lavorato."""

    other_hazard: int = 0
    not_before_cutoff: int = 0
    open_episode: int = 0
    excluded_episode: int = 0
    frozen_period: int = 0
    unplaced: int = 0
    too_far: int = 0
    low_coverage: int = 0
    excluded_episodes: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Analog:
    """Un episodio passato simile, rappresentato dal suo evento più vicino."""

    event: Evento
    place: Place
    signature: Signature | None
    distance_km: float
    season_gap_days: float
    terms: dict[Term, float]
    weight_coverage: float
    dissimilarity: float


def cutoff(at: datetime, h: HazardAnalogs) -> datetime:
    """L'ultimo istante che un candidato non deve raggiungere."""
    return at - timedelta(hours=h.embargo_hours)


def last_reading_day(t: datetime, w: TriggerWindow) -> date:
    """L'ultimo giorno la cui lettura di mezzogiorno è anteriore (o uguale) a ``t``."""
    return (t - timedelta(hours=w.reading_hour_utc)).date()


def eligible(
    events: Iterable[Evento],
    *,
    hazard: HazardType,
    at: datetime,
    purpose: Purpose,
    h: HazardAnalogs,
    exclude_episodes: Iterable[str] = (),
) -> tuple[list[Evento], Exclusions]:
    """Gli eventi che possono fare da analogo, e quanti ne ha tolti ogni regola."""
    limite = cutoff(at, h)
    esclusi = set(exclude_episodes)
    stesso: list[Evento] = []
    ex = Exclusions()
    for e in events:
        if e.hazard is not hazard:
            ex.other_hazard += 1
        else:
            stesso.append(e)
    aperti = {e.episodio for e in stesso if e.quando >= limite}
    out: list[Evento] = []
    for e in stesso:
        if e.quando >= limite:
            ex.not_before_cutoff += 1
        elif e.episodio in aperti:
            ex.open_episode += 1
        elif e.episodio in esclusi:
            ex.excluded_episode += 1
        elif purpose == "calibration" and e.periodo != "calibrazione":
            ex.frozen_period += 1
        else:
            out.append(e)
    ex.excluded_episodes = sorted((aperti | esclusi) & {e.episodio for e in stesso})
    return out, ex


def distance_km(a: Place, b: Place) -> float:
    """Distanza in km su EPSG:3035 (LAEA Europa)."""
    return math.hypot(a.x_m - b.x_m, a.y_m - b.y_m) / 1000.0


def season_gap_days(a: datetime, b: datetime) -> float:
    """Giorni fra due date nel calendario, ignorando l'anno: 0 … mezzo anno."""
    d = abs(a.timetuple().tm_yday - b.timetuple().tm_yday)
    return min(d, 2 * _MEZZO_ANNO - d)


def _scalato(a: float | None, b: float | None, scala: float) -> float | None:
    if a is None or b is None:
        return None
    return min(abs(a - b) / scala, 1.0)


def terms(
    query: Query, place: Place, when: datetime, sig: Signature | None, h: HazardAnalogs
) -> dict[Term, float | None]:
    """Ogni termine in [0, 1] (0 = uguale), ``None`` dove una delle due parti non è nota."""
    s = h.scales
    altra = sig or Signature()
    return {
        "distance": min(distance_km(query.place, place) / s.distance_km, 1.0),
        "region": 0.0 if query.place.region == place.region else 1.0,
        "season": season_gap_days(query.at, when) / _MEZZO_ANNO,
        "rain": _scalato(query.signature.rain_mm, altra.rain_mm, s.rain_mm),
        "antecedent": _scalato(query.signature.antecedent_mm, altra.antecedent_mm, s.antecedent_mm),
        "fwi": _scalato(query.signature.fwi, altra.fwi, s.fwi),
        "static": _scalato(query.place.static, place.static, s.static),
    }


def dissimilarity(t: Mapping[Term, float | None], w: Weights) -> tuple[float, float]:
    """Media pesata dei termini noti e la quota del peso che hanno coperto."""
    pesi = w.as_dict()
    totale = sum(pesi.values())
    noti = {k: v for k, v in t.items() if v is not None and pesi[k] > 0}
    coperto = sum(pesi[k] for k in noti)
    if coperto <= 0:
        return 1.0, 0.0
    return sum(pesi[k] * v for k, v in noti.items()) / coperto, coperto / totale


@dataclass(frozen=True, slots=True)
class Candidate:
    event: Evento
    place: Place


def located(
    events: Sequence[Evento],
    places: Mapping[str, Place],
    query: Query,
    h: HazardAnalogs,
    ex: Exclusions,
) -> list[Candidate]:
    """Gli eventi con un luogo, entro la distanza massima o nella stessa regione."""
    out: list[Candidate] = []
    for e in events:
        p = places.get(e.istat)
        if p is None:
            ex.unplaced += 1
        elif p.region != query.place.region and distance_km(query.place, p) > h.max_distance_km:
            ex.too_far += 1
        else:
            out.append(Candidate(e, p))
    return out


def shortlist(
    candidates: Sequence[Candidate], query: Query, h: HazardAnalogs, pool: int
) -> list[Candidate]:
    """I ``pool`` candidati più vicini senza la firma d'innesco (luogo, stagione, terreno)."""

    def chiave(c: Candidate) -> tuple[float, str, str]:
        t = terms(query, c.place, c.event.quando, None, h)
        return dissimilarity(t, h.weights)[0], c.event.quando.isoformat(), c.event.chiave

    return sorted(candidates, key=chiave)[:pool]


def rank(
    candidates: Sequence[Candidate],
    signatures: Sequence[Signature | None],
    query: Query,
    cfg: AnalogsConfig,
    k: int,
    ex: Exclusions,
) -> list[Analog]:
    """I K episodi più simili: per ciascuno conta il suo evento più vicino.

    ``signatures`` è allineato a ``candidates``. A parità di
    dissomiglianza vince l'evento più recente, poi la chiave: il risultato non
    dipende dall'ordine di arrivo.
    """
    h = cfg.hazards[query.hazard]
    per_episodio: dict[str, list[Analog]] = defaultdict(list)
    for c, sig in zip(candidates, signatures, strict=True):
        t = terms(query, c.place, c.event.quando, sig, h)
        d, coperto = dissimilarity(t, h.weights)
        if coperto < cfg.min_weight_coverage:
            ex.low_coverage += 1
            continue
        per_episodio[c.event.episodio].append(
            Analog(
                event=c.event,
                place=c.place,
                signature=sig,
                distance_km=distance_km(query.place, c.place),
                season_gap_days=season_gap_days(query.at, c.event.quando),
                terms={k_: v for k_, v in t.items() if v is not None},
                weight_coverage=coperto,
                dissimilarity=d,
            )
        )

    def ordine(a: Analog) -> tuple[float, float, str]:
        return a.dissimilarity, -a.event.quando.timestamp(), a.event.chiave

    migliori = [min(gruppo, key=ordine) for gruppo in per_episodio.values()]
    return sorted(migliori, key=ordine)[:k]


__all__ = [
    "Analog",
    "AnalogsConfig",
    "Candidate",
    "Exclusions",
    "HazardAnalogs",
    "Place",
    "Purpose",
    "Query",
    "Signature",
    "StaticSource",
    "Term",
    "TriggerWindow",
    "Weights",
    "config",
    "cutoff",
    "dissimilarity",
    "distance_km",
    "eligible",
    "last_reading_day",
    "located",
    "rank",
    "read_config",
    "season_gap_days",
    "shortlist",
    "terms",
]
