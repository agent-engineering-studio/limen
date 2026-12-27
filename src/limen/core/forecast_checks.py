"""I controlli sulle previsioni: quali dati aspettano e a che punto sono (#1048).

Puro: riceve i conteggi già letti (:class:`Facts`) e l'ultima corsa del
laboratorio, e dice lo stato di ogni controllo di ``config/forecast_checks.yaml``.
Un conteggio illeggibile è ``unknown``, mai «in attesa» e mai «superato».
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import cache
from importlib import resources
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.lab import valida
from limen.core.models.hazard import HazardType

State = Literal["waiting", "mature", "running", "passed", "failed", "inconclusive", "unknown"]

_PER_HAZARD = tuple(f"{k}_{h.value}" for k in ("events", "episodes") for h in HazardType)

#: Ogni conteggio che un controllo può aspettare.
FACTS: tuple[str, ...] = (
    "always",
    "comparable_days",
    "consistency_days",
    "episodes_any",
    "events_any",
    "explained_errors",
    "fact_check_streak",
    "glofas_v5_verified",
    "limen_errors",
    "measured_days",
    "rain_days",
    *_PER_HAZARD,
)

type Facts = Mapping[str, int | None]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Text(_Strict):
    it: str = Field(min_length=1)
    en: str = Field(min_length=1)


class Condition(_Strict):
    fact: str
    at_least: int = Field(ge=1)


class Ready(Condition):
    also: Condition | None = Field(default=None, alias="and")

    def conditions(self) -> tuple[Condition, ...]:
        return (self,) if self.also is None else (self, self.also)


class Run(_Strict):
    command: str
    parameters: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _runnable(self) -> Self:
        valida(self.command, self.parameters, [])
        return self


class Closed(_Strict):
    state: Literal["passed", "failed", "withdrawn"]
    on: date
    note: str = Field(min_length=1)


class Check(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    issue: int = Field(gt=0)
    hazard: HazardType | None = None
    title: Text
    waits_for: Text
    criterion: Text
    next_step: Text
    ready: Ready
    run: Run | None = None
    every: Literal["day", "week", "month"] | None = None
    decision: bool = False
    repeats: bool = False
    closed: Closed | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for c in self.ready.conditions():
            if self.fact_name(c) not in FACTS:
                raise ValueError(f"{self.id}: conteggio sconosciuto {c.fact!r}")
        if (self.run is None) != (self.every is None):
            raise ValueError(f"{self.id}: `run` e `every` vanno insieme")
        if self.repeats and (self.run is None or self.decision or self.closed is not None):
            raise ValueError(f"{self.id}: un controllo che si ripete corre e non si chiude")
        return self

    def fact_name(self, c: Condition) -> str:
        return c.fact.replace("{hazard}", self.hazard.value if self.hazard else "any")

    @property
    def run_name(self) -> str:
        """Il nome nella coda del laboratorio, che dedupa per nome e periodo."""
        return f"Controllo · {self.title.it}"


class Register(_Strict):
    version: Literal[1]
    checks: tuple[Check, ...]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        for what in ([c.id for c in self.checks], [c.run_name for c in self.checks]):
            if len(set(what)) != len(what):
                raise ValueError("controlli ripetuti")
        return self


def read_register(text: str) -> Register:
    return Register.model_validate(yaml.safe_load(text))


@cache
def register() -> Register:
    return read_register(
        resources.files("limen.config").joinpath("forecast_checks.yaml").read_text("utf-8")
    )


@dataclass(frozen=True, slots=True)
class Progress:
    """Un conteggio e il valore che serve; ``value`` ``None``: non letto."""

    fact: str
    value: int | None
    needed: int


@dataclass(frozen=True, slots=True)
class CheckStatus:
    check: Check
    state: State
    progress: tuple[Progress, ...]
    needs_decision: bool
    #: L'ultima corsa: ``esperimenti_repo.latest_by_names``.
    last_run: Mapping[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        c, last = self.check, self.last_run
        return {
            "id": c.id,
            "issue": c.issue,
            "hazard": c.hazard.value if c.hazard else None,
            "title": c.title.model_dump(),
            "waits_for": c.waits_for.model_dump(),
            "criterion": c.criterion.model_dump(),
            "next_step": c.next_step.model_dump(),
            "every": c.every,
            "repeats": c.repeats,
            "state": self.state,
            "needs_decision": self.needs_decision,
            "progress": [
                {"fact": p.fact, "value": p.value, "needed": p.needed} for p in self.progress
            ],
            "closed": None if c.closed is None else c.closed.model_dump(mode="json"),
            "last_run": None
            if last is None
            else {
                "id": last["id"],
                "state": last["stato"],
                "finished_at": None if last["finito_at"] is None else last["finito_at"].isoformat(),
                "outcome": last["outcome"],
            },
        }


def progress(check: Check, facts: Facts) -> tuple[Progress, ...]:
    return tuple(
        Progress(name, facts.get(name), c.at_least)
        for c in check.ready.conditions()
        for name in (check.fact_name(c),)
    )


def is_mature(check: Check, facts: Facts) -> bool | None:
    """``None`` se un conteggio che serve a saperlo non è leggibile."""
    seen = progress(check, facts)
    if any(p.value is not None and p.value < p.needed for p in seen):
        return False
    return None if any(p.value is None for p in seen) else True


def evaluate(check: Check, facts: Facts, last_run: Mapping[str, Any] | None) -> CheckStatus:
    mature = is_mature(check, facts)
    finished = last_run is not None and last_run["stato"] == "finito"
    state: State
    decision = False
    if check.closed is not None:
        state = "failed" if check.closed.state == "failed" else "passed"
    elif mature is None:
        state = "unknown"
    elif not mature:
        state = "waiting"
    elif last_run is not None and last_run["stato"] == "in_corso":
        state = "running"
    elif check.run is None:
        # Senza una corsa il conteggio è già l'esito, se non serve una persona.
        state, decision = ("mature", True) if check.decision else ("passed", False)
    elif finished and last_run is not None and last_run["outcome"] == "inconclusive":
        state, decision = "inconclusive", check.decision
    else:
        state, decision = "mature", check.decision and finished
    return CheckStatus(check, state, progress(check, facts), decision, last_run)


def due(facts: Facts, reg: Register | None = None) -> list[Check]:
    """I controlli maturi e aperti che hanno una corsa da mettere in coda."""
    return [
        c
        for c in (reg or register()).checks
        if c.run is not None and c.closed is None and is_mature(c, facts)
    ]


def streak(days: Mapping[date, bool], today: date) -> int:
    """I giorni di fila riusciti senza interventi, fino a oggi o a ieri.

    ``days``: giorno → vero se la verifica è finita da sola. Oggi può non
    essere ancora passato: non interrompe la fila, ma se c'è ed è falso sì."""
    n = 0
    day = today if today in days else date.fromordinal(today.toordinal() - 1)
    while days.get(day):
        n += 1
        day = date.fromordinal(day.toordinal() - 1)
    return n


__all__ = [
    "FACTS",
    "Check",
    "CheckStatus",
    "Closed",
    "Condition",
    "Facts",
    "Progress",
    "Ready",
    "Register",
    "Run",
    "State",
    "due",
    "evaluate",
    "is_mature",
    "progress",
    "read_register",
    "register",
    "streak",
]
