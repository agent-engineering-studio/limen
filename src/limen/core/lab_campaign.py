"""Le campagne a più fedeltà del laboratorio, la parte pura (#876).

Una campagna confronta i punti della griglia di una manopola del planner con
il successive halving di :mod:`limen_ml.fidelity`: la politica dice cosa
misurare e perché ogni candidato si è fermato; Limen tiene la coda, il
broker, il database e il costo vero delle corse.

- :func:`config` legge ``config/lab_campaigns.yaml``;
- :func:`ladder` costruisce i gradini (annidati, costo crescente) e rifiuta
  un sottoinsieme fuori dal periodo di calibrazione del catalogo o dentro il
  periodo sigillato: la politica non li vede mai;
- :func:`candidates` sono i punti della griglia della manopola;
- :func:`requests_for` traduce una valutazione (un candidato su un gradino) nelle
  richieste di corsa, una per sottoinsieme, che il broker valida;
- :func:`subset_value` legge la metrica dalle metriche di una corsa finita:
  senza eventi è ``None`` (non misurato), mai zero.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import date
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from limen_agents.research import ExperimentRequest
from limen_ml import fidelity as fi
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.lab import COMANDI
from limen.core.lab_broker import PlannerPolicy, last_day_before
from limen.core.lab_spazio import NumberVar, space

Strategy = Literal["halving", "random"]
#: L'ipotesi delle richieste di una campagna, nel nome della corsa.
HYPOTHESIS = "campagna"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Subset(_Strict):
    region: str
    start: date
    end: date
    cost_hours: float = Field(gt=0)

    @property
    def id(self) -> str:
        return f"{self.region}:{self.start.isoformat()}:{self.end.isoformat()}"


class Rung(_Strict):
    name: str
    subsets: tuple[Subset, ...] = Field(min_length=1)


class Metric(_Strict):
    numerator: str
    denominator: str
    #: Un valore che deve esserci perché la metrica sia misurata (la soglia a
    #: pari carico: senza, il backtest scrive 0 colti ma non ha misurato).
    requires: str | None = None


class Campaign(_Strict):
    command: str
    knob: str
    metric: Metric
    eta: int = Field(default=3, ge=2)
    aggregate: fi.Aggregate = "worst"
    seed: int = 0
    budget_hours: float = Field(gt=0)
    rungs: tuple[Rung, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _knob_is_a_planner_number(self) -> Campaign:
        rule = COMANDI.get(self.command)
        if rule is None or rule.aoi is None or rule.window is None or rule.hazard is None:
            raise ValueError(f"{self.command}: non è un backtest con regione e finestra")
        v = space().commands[self.command].variables.get(self.knob)
        if not isinstance(v, NumberVar) or not v.planner or not v.step:
            raise ValueError(f"{self.knob}: non è una manopola numerica del planner con passo")
        ids = [s.id for r in self.rungs for s in r.subsets]
        if len(set(ids)) != len(ids):
            raise ValueError("un sottoinsieme compare due volte")
        return self


class CampaignsConfig(_Strict):
    version: int
    campaigns: dict[str, Campaign]


def _text() -> str:
    return resources.files("limen.config").joinpath("lab_campaigns.yaml").read_text("utf-8")


@cache
def config() -> CampaignsConfig:
    return CampaignsConfig.model_validate(yaml.safe_load(_text()))


def config_sha256() -> str:
    return hashlib.sha256(_text().encode()).hexdigest()


def campaign_for(hazard: str, cfg: CampaignsConfig | None = None) -> Campaign:
    c = (cfg or config()).campaigns.get(hazard)
    if c is None:
        raise ValueError(f"nessuna campagna configurata per {hazard}")
    if COMANDI[c.command].hazard != hazard:
        raise ValueError(f"{c.command} non misura {hazard}")
    return c


def candidates(c: Campaign) -> dict[str, float]:
    """``{"0.15": 0.15, …}``: ogni punto della griglia della manopola, l'id è il valore."""
    v = space().commands[c.command].variables[c.knob]
    assert isinstance(v, NumberVar) and v.step
    n = round((v.high - v.low) / v.step)
    return {f"{x:g}": x for x in _points(v.low, v.step, n)}


def _points(low: float, step: float, n: int) -> list[float]:
    return [round(low + i * step, 6) for i in range(n + 1)]


def _subsets_by_id(c: Campaign) -> dict[str, Subset]:
    return {s.id: s for r in c.rungs for s in r.subsets}


def ladder(
    c: Campaign,
    *,
    calibration: tuple[date, date],
    sealed_from: date | None,
    strategy: Strategy = "halving",
) -> fi.Ladder:
    """I gradini della campagna; ``random`` tiene solo quello pieno.

    Un sottoinsieme fuori dal periodo di calibrazione, o oltre l'ultimo giorno
    prima del sigillato, va nell'holdout della scala: la libreria rifiuta la
    scala (``HoldoutExposedError``) invece di farlo vedere alla politica.
    """
    held: set[str] = set()
    for s in _subsets_by_id(c).values():
        if s.start < calibration[0] or s.end > calibration[1]:
            held.add(s.id)
        if sealed_from is not None and s.end > last_day_before(sealed_from):
            held.add(s.id)
    rungs: list[fi.Fidelity] = []
    seen: list[Subset] = []
    for r in c.rungs:
        seen = [*seen, *r.subsets]
        rungs.append(
            fi.Fidelity(
                r.name, tuple(s.id for s in seen), round(sum(s.cost_hours for s in seen), 6)
            )
        )
    if strategy == "random":
        rungs = rungs[-1:]
    return fi.Ladder(tuple(rungs), holdout=frozenset(held))


def requests_for(
    c: Campaign, hazard: str, knob_value: float, fidelity: fi.Fidelity, p: PlannerPolicy
) -> dict[str, ExperimentRequest]:
    """``{sottoinsieme: richiesta}`` per misurare un candidato su un gradino."""
    kind = next((k for k, cmd in p.kinds.items() if cmd == c.command), None)
    if kind is None:
        raise ValueError(f"{c.command}: nessun tipo di misura del broker lo esegue")
    subsets = _subsets_by_id(c)
    return {
        sid: ExperimentRequest(
            hazard,
            kind,
            subsets[sid].region,
            subsets[sid].start,
            subsets[sid].end,
            {c.knob: knob_value},
            HYPOTHESIS,
            (),
        )
        for sid in fidelity.subsets
    }


def _path(m: Mapping[str, Any], dotted: str) -> Any:
    cur: Any = m
    for part in dotted.split("."):
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(part)
    return cur


def subset_value(metrics: Mapping[str, Any] | None, metric: Metric) -> float | None:
    """La metrica di una corsa finita; ``None`` se non c'è o se non ci sono eventi."""
    if not metrics:
        return None
    if metric.requires is not None and _path(metrics, metric.requires) is None:
        return None
    num, den = _path(metrics, metric.numerator), _path(metrics, metric.denominator)
    if isinstance(num, bool) or isinstance(den, bool):
        return None
    if not isinstance(num, int | float) or not isinstance(den, int | float) or den <= 0:
        return None
    return float(num) / float(den)


def run_hours(seconds: float | None, nominal: float) -> float:
    """Il costo vero di una corsa, in ore; la stima se la durata non c'è."""
    return nominal if seconds is None else max(seconds, 0.0) / 3600.0


def calibration_period(hazard: str) -> tuple[date, date]:
    from limen.core.catalogo_verita import configurazione
    from limen.core.models.hazard import HazardType

    return configurazione().periodi[HazardType(hazard)]["calibrazione"]


def ladder_to_dict(lad: fi.Ladder) -> dict[str, Any]:
    return {
        "rungs": [{"name": f.name, "subsets": list(f.subsets), "cost": f.cost} for f in lad.rungs],
        "holdout": sorted(lad.holdout),
    }


def ladder_from_dict(d: Mapping[str, Any]) -> fi.Ladder:
    return fi.Ladder(
        tuple(
            fi.Fidelity(str(r["name"]), tuple(r["subsets"]), float(r["cost"])) for r in d["rungs"]
        ),
        holdout=frozenset(d["holdout"]),
    )


def subset_of(c: Campaign, subset_id: str) -> Subset:
    return _subsets_by_id(c)[subset_id]


__all__ = [
    "HYPOTHESIS",
    "Campaign",
    "CampaignsConfig",
    "Metric",
    "Rung",
    "Strategy",
    "Subset",
    "calibration_period",
    "campaign_for",
    "candidates",
    "config",
    "config_sha256",
    "ladder",
    "ladder_from_dict",
    "ladder_to_dict",
    "requests_for",
    "run_hours",
    "subset_of",
    "subset_value",
]
