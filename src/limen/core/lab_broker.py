"""Il broker delle proposte del planner (#870). Puro.

Il planner AI (``limen_agents.research.propose``) restituisce
:class:`~limen_agents.research.ExperimentRequest` già passate dal Supervisor
della libreria. Il broker non si fida: le traduce in una corsa del
laboratorio e le valida di nuovo contro le regole di Limen, cioè
``config/lab_planner.yaml`` (tipi di misura, regioni, finestra, periodo
sigillato) e ``config/lab_spazio.yaml`` (via :func:`limen.core.lab.valida`).
Non mette in coda niente: dice cosa verrebbe eseguito, o perché no.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from importlib import resources

import yaml
from limen_agents.research import ExperimentRequest, Scope
from pydantic import BaseModel, ConfigDict, Field

from limen.core.lab import COMANDI, ParametriNonValidiError, identita, valida
from limen.core.lab_spazio import format_number, planner_bounds, window_value


class BreakerSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    failures: int = Field(ge=1)
    cooldown_hours: float = Field(gt=0)


class PlannerSettings(BaseModel):
    """Il blocco ``planner`` di ``config/lab_planner.yaml`` (#870 parte 2)."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    evidence_limit: int = Field(ge=0)
    max_proposals: int = Field(ge=1)
    max_tokens: int | None = Field(default=None, ge=1000)
    breaker: BreakerSettings
    questions: dict[str, str]


class PlannerPolicy(BaseModel):
    """``config/lab_planner.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: int = Field(ge=1)
    kinds: dict[str, str]
    regions: tuple[str, ...] = Field(min_length=1)
    earliest: date
    max_window_days: int = Field(ge=1)
    max_proposals_per_day: int = Field(ge=0)
    max_enqueued_per_day: int = Field(ge=0)
    priority: int
    planner: PlannerSettings


@cache
def policy() -> PlannerPolicy:
    text = resources.files("limen.config").joinpath("lab_planner.yaml").read_text("utf-8")
    p = PlannerPolicy.model_validate(yaml.safe_load(text))
    for kind, comando in p.kinds.items():
        rule = COMANDI.get(comando)
        if rule is None or rule.window is None or rule.aoi is None or rule.hazard is None:
            raise ValueError(f"{kind} → {comando}: non è un backtest con regione e finestra")
    return p


def kinds_for(hazard: str, p: PlannerPolicy) -> dict[str, str]:
    return {k: c for k, c in p.kinds.items() if COMANDI[c].hazard == hazard}


def scope_for(hazard: str, today: date, sealed_from: date | None, p: PlannerPolicy) -> Scope:
    """Cosa il modello può proporre per ``hazard`` oggi: mai il periodo sigillato."""
    kinds = kinds_for(hazard, p)
    bounds: dict[str, tuple[float, float]] = {}
    for comando in kinds.values():
        bounds.update(planner_bounds(comando))
    end = today - timedelta(days=1)
    if sealed_from is not None:
        end = min(end, last_day_before(sealed_from))
    return Scope(
        hazard=hazard,
        regions=frozenset(p.regions),
        start=p.earliest,
        end=end,
        kinds=frozenset(kinds),
        parameters=bounds,
        holdout=None if sealed_from is None else (sealed_from, date.max),
    )


def last_day_before(sealed_from: date) -> date:
    """L'ultimo giorno che una corsa del planner può toccare prima del sigillato.

    Due giorni prima, non uno: una fine «giorno prima, 23:00Z» d'inverno è la
    mezzanotte italiana del primo giorno sigillato, dove il catalogo mette gli
    eventi senza ora (#870)."""
    return sealed_from - timedelta(days=2)


@dataclass(frozen=True, slots=True)
class BrokeredRun:
    """La corsa che una richiesta diventerebbe, già validata."""

    hazard: str
    comando: str
    parametri: dict[str, str]
    identita: str
    nome: str


def broker(
    req: ExperimentRequest,
    *,
    today: date,
    sealed_from: date | None,
    p: PlannerPolicy,
) -> tuple[BrokeredRun | None, list[str]]:
    """La corsa, o ``None`` e tutti i motivi del rifiuto."""
    reasons: list[str] = []
    comando = p.kinds.get(req.kind)
    if comando is None:
        return None, [f"tipo di misura non ammesso: {req.kind}"]
    rule = COMANDI[comando]
    if rule.hazard != req.hazard:
        reasons.append(f"{req.kind} misura {rule.hazard}, non {req.hazard}")
    if req.region not in p.regions:
        reasons.append(f"regione non ammessa: {req.region}")
    if req.start < p.earliest:
        reasons.append(f"inizio prima di {p.earliest}")
    if req.start > req.end:
        reasons.append("l'inizio deve venire prima della fine")
    if req.end >= today:
        reasons.append("la fine deve essere nel passato")
    if (req.end - req.start).days > p.max_window_days:
        reasons.append(f"finestra oltre {p.max_window_days} giorni")
    if sealed_from is not None and req.end > last_day_before(sealed_from):
        reasons.append(f"tocca il periodo sigillato dal {sealed_from}")
    bounds = planner_bounds(comando)
    for name in sorted(req.parameters):
        if name not in bounds:
            reasons.append(f"parametro non proponibile per {comando}: {name}")
    if reasons:
        return None, reasons
    assert rule.aoi is not None and rule.window is not None
    start_var, end_var = rule.window
    parametri = {
        **rule.obbligatorie,
        rule.aoi: req.region,
        start_var: window_value(comando, start_var, req.start, end=False),
        end_var: window_value(comando, end_var, req.end, end=True),
        **{k: format_number(k, comando, v) for k, v in req.parameters.items()},
    }
    try:
        parametri = valida(comando, parametri, [])
    except ParametriNonValidiError as exc:
        return None, [str(exc)]
    knobs = ", ".join(f"{k.split('_', 2)[-1]}={v}" for k, v in sorted(req.parameters.items()))
    nome = f"planner · {req.hypothesis} · {req.region} {req.start}→{req.end}" + (
        f" · {knobs}" if knobs else ""
    )
    return (
        BrokeredRun(
            req.hazard, comando, parametri, identita(comando, req.hazard, parametri, []), nome
        ),
        [],
    )


def daily_budget_left(proposed_today: int, p: PlannerPolicy) -> int:
    return max(p.max_proposals_per_day - proposed_today, 0)


__all__ = [
    "BrokeredRun",
    "PlannerPolicy",
    "broker",
    "daily_budget_left",
    "kinds_for",
    "last_day_before",
    "policy",
    "scope_for",
]
