"""La regola d'allerta per comune, pura (#884).

Nessun database, nessuna rete: dalla serie oraria di un comune allo stato
dell'allerta. La regola di base sta in ``config/alert_rule.yaml``.

Un comune senza ore misurate ha stato ``None``, mai ``False``: «non misurato»
non è «nessun pericolo».
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Literal, cast
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core.alert_rule_search import apply_rule, normalize
from limen.core.benchmark import Serie
from limen.core.models.hazard import HazardType


class AlertRuleParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    aggregation: Literal["day", "max", "mean", "ewma"]
    window_days: int = Field(ge=1)
    decay: float = Field(ge=0.0, le=1.0)
    cutoff: float = Field(ge=0.0, le=1.0)


class _Staleness(BaseModel):
    """Ore oltre le quali l'ultima misura di un comune non vale più «adesso»."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    landslide: float = Field(ge=1)
    flood: float = Field(ge=1)
    wildfire: float = Field(ge=1)


class _BaseRules(BaseModel):
    """``config/alert_rule.yaml``: un blocco per pericolo."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    landslide: AlertRuleParams
    flood: AlertRuleParams
    wildfire: AlertRuleParams
    max_staleness_hours: _Staleness


def _text() -> str:
    return resources.files("limen.config").joinpath("alert_rule.yaml").read_text("utf-8")


@cache
def _base_rules() -> _BaseRules:
    return _BaseRules.model_validate(yaml.safe_load(_text()))


def base_rule(hazard: HazardType) -> AlertRuleParams:
    """La regola di base del pericolo, letta dallo YAML."""
    return cast(AlertRuleParams, getattr(_base_rules(), hazard.value))


def staleness_limit(hazard: HazardType) -> timedelta:
    """Quanto può essere vecchia l'ultima misura di un comune per valere «adesso»."""
    return timedelta(hours=getattr(_base_rules().max_staleness_hours, hazard.value))


def comune_day_values(hourly: Mapping[str, Mapping[datetime, float | None]], tz: ZoneInfo) -> Serie:
    """Dal punteggio orario del comune al massimo del giorno locale.

    Rispecchia ``benchmark.serie_da_orario`` (che prende array allineati a una
    lista di ore, qui invece una mappa ora -> valore): massimo sulle ore
    misurate, ``None`` se il giorno non ne ha. Un valore ``None`` o NaN è
    un'ora non misurata e non entra nel massimo.

    Differenza voluta con ``serie_da_orario``: quella scarta i giorni a cui
    manca l'ora 00 o la 23 (serve un carico di backtest su giorni interi),
    qui un giorno parziale vale il massimo delle ore presenti, perché
    l'allerta in produzione deve scattare sul giorno in corso mentre si
    compone.
    """
    out: dict[str, dict[date, float | None]] = {}
    for comune, per_hour in hourly.items():
        days: dict[date, list[float]] = defaultdict(list)
        for t, v in per_hour.items():
            giorno = days[t.astimezone(tz).date()]
            if v is not None and not math.isnan(v):
                giorno.append(v)
        out[comune] = {g: max(vals, default=None) for g, vals in days.items()}
    return out


def comune_alert_states(
    series: Serie, params: AlertRuleParams, day: date
) -> dict[str, bool | None]:
    """Lo stato dell'allerta per comune nel giorno ``day``.

    ``None`` se il comune non è misurato quel giorno (o non ha il giorno).
    """
    rule = normalize(params.model_dump(exclude={"cutoff"}))
    transformed = apply_rule(series, rule)
    states: dict[str, bool | None] = {}
    for comune, per_day in transformed.items():
        v = per_day.get(day)
        states[comune] = None if v is None else v >= params.cutoff
    return states
