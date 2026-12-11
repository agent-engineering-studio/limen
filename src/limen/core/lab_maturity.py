"""La maturità di un territorio per pericolo, per la dashboard ``#/lab``.

Funzioni pure sulle righe di ``verifiche_eventi``; le soglie sono in
``config/lab_maturity.yaml``. Le stesse regole di ``limen verifications-report``:
i ``non_verificabile`` restano fuori dal denominatore, e la quota presa si
legge solo accanto al tasso di base.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field

#: Le classi che fanno «già in allerta nei giorni di fondo».
_ALMENO_MODERATO = frozenset({"Moderate", "High", "VeryHigh"})


class Level(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    level: int = Field(ge=1, le=4)
    min_events: int = Field(ge=1)
    min_lift: float = Field(ge=0)


class MaturityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    hit_window_hours: float = Field(gt=0)
    #: Quanto tarda un evento ad arrivare nel catalogo (raccolta e sincronie
    #: giornaliere): prima, un'allerta senza evento è da giudicare (#1020).
    verification_lag_hours: float = Field(ge=0)
    levels: tuple[Level, ...]


@cache
def config() -> MaturityConfig:
    text = resources.files("limen.config").joinpath("lab_maturity.yaml").read_text("utf-8")
    return MaturityConfig.model_validate(yaml.safe_load(text))


@dataclass(frozen=True, slots=True)
class Outcome:
    """Quanto serve di una verifica: esito, anticipo sopra lo sfondo, classe di fondo."""

    esito: str
    lead_hours: float | None
    background: str | None


@dataclass(frozen=True, slots=True)
class Score:
    events: int
    hits: int
    background: int

    @property
    def hit_rate(self) -> float | None:
        return self.hits / self.events if self.events else None

    @property
    def base_rate(self) -> float | None:
        return self.background / self.events if self.events else None

    @property
    def lift(self) -> float | None:
        """Quota presa sul tasso di base; infinito se il caso è zero e qualcosa è preso."""
        if not self.events:
            return None
        if self.background == 0:
            return math.inf if self.hits else 0.0
        return (self.hits / self.events) / (self.background / self.events)


def within_hit_window(lead_hours: float, hit_window_hours: float) -> bool:
    """«Preso» quanto all'anticipo: entro la finestra; oltre è mancato (#978).

    L'unica definizione: la usano :func:`is_hit` e ``lab_checks.pair_status``."""
    return lead_hours <= hit_window_hours


def is_hit(o: Outcome, cfg: MaturityConfig) -> bool:
    """Anticipata sopra lo sfondo, entro la finestra. Una misura vecchia senza
    l'anticipo calcolato conta per il suo esito."""
    return o.esito == "anticipata" and (
        o.lead_hours is None or within_hit_window(o.lead_hours, cfg.hit_window_hours)
    )


def score(outcomes: Iterable[Outcome], cfg: MaturityConfig | None = None) -> Score:
    c = cfg or config()
    valide = [o for o in outcomes if o.esito != "non_verificabile"]
    return Score(
        events=len(valide),
        hits=sum(is_hit(o, c) for o in valide),
        background=sum(o.background in _ALMENO_MODERATO for o in valide),
    )


def level(s: Score, cfg: MaturityConfig | None = None) -> int | None:
    """0-4; ``None`` senza eventi confrontati («non ancora misurato»)."""
    if not s.events:
        return None
    c = cfg or config()
    lift = s.lift or 0.0
    reached = [lv.level for lv in c.levels if s.events >= lv.min_events and lift >= lv.min_lift]
    return max(reached, default=0)


__all__ = [
    "MaturityConfig",
    "Outcome",
    "Score",
    "config",
    "is_hit",
    "level",
    "score",
    "within_hit_window",
]
