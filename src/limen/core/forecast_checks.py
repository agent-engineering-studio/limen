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
    "glofas_v5_cycle",
    "limen_errors",
    "measured_days",
    "rain_days",
    *_PER_HAZARD,
)

#: Che cosa non si è potuto leggere, per dirlo accanto a «non so».
_UNREAD: dict[str, tuple[str, str]] = {
    "comparable_days": ("le previsioni per comune", "the forecasts per comune"),
    "consistency_days": ("le previsioni per comune", "the forecasts per comune"),
    "measured_days": ("le previsioni per comune", "the forecasts per comune"),
    "fact_check_streak": ("i giorni di fact-checking", "the fact-checking days"),
    "rain_days": (
        "l'archivio del radar o quello delle previsioni",
        "the radar archive or the forecast archive",
    ),
    "limen_errors": ("le corse del laboratorio", "the laboratory runs"),
    "explained_errors": ("le corse del laboratorio", "the laboratory runs"),
    "glofas_v5_cycle": ("le corse del laboratorio", "the laboratory runs"),
    "always": ("le corse del laboratorio", "the laboratory runs"),
}
_UNREAD_EVENTS = ("il registro degli eventi", "the register of events")

type Facts = Mapping[str, int | None]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Text(_Strict):
    it: str = Field(min_length=1)
    en: str = Field(min_length=1)


class NextStep(_Strict):
    """La mossa per ogni esito."""

    passed: Text
    failed: Text
    inconclusive: Text

    def text(self) -> Text:
        return Text(
            it=f"se è superato, {self.passed.it}; se non è superato, {self.failed.it}; "
            f"se i casi non bastano, {self.inconclusive.it}",
            en=f"if passed, {self.passed.en}; if not passed, {self.failed.en}; "
            f"if the cases are too few, {self.inconclusive.en}",
        )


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
    next_step: NextStep | Text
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
        if self.repeats != isinstance(self.next_step, Text):
            raise ValueError(f"{self.id}: serve una mossa per ogni esito, o una sola se si ripete")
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
    #: L'ultima corsa finita, con un rapporto.
    last_run: Mapping[str, Any] | None
    #: Lo stato della corsa più recente, anche in coda o fallita.
    newest_state: str | None = None

    def reason(self) -> dict[str, str] | None:
        """Che cosa non si è letto; ``None`` se lo stato si conosce."""
        if self.state != "unknown":
            return None
        what = {_UNREAD.get(p.fact, _UNREAD_EVENTS) for p in self.progress if p.value is None}
        what = what or {_UNREAD["always"]}
        return {
            lang: f"{said} {', '.join(sorted(w[k] for w in what))}"
            for k, (lang, said) in enumerate((("it", "non si legge:"), ("en", "not readable:")))
        }

    def as_dict(self) -> dict[str, Any]:
        c, last = self.check, self.last_run
        return {
            "id": c.id,
            "issue": c.issue,
            "hazard": c.hazard.value if c.hazard else None,
            "title": c.title.model_dump(),
            "waits_for": c.waits_for.model_dump(),
            "criterion": c.criterion.model_dump(),
            "next_step": (
                c.next_step if isinstance(c.next_step, Text) else c.next_step.text()
            ).model_dump(),
            "every": c.every,
            "repeats": c.repeats,
            "state": self.state,
            "reason": self.reason(),
            "needs_decision": self.needs_decision,
            "newest_run_state": self.newest_state,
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


def evaluate(
    check: Check,
    facts: Facts,
    newest: Mapping[str, Any] | None,
    finished: Mapping[str, Any] | None = None,
    *,
    runs_read: bool = True,
) -> CheckStatus:
    """``newest``: la corsa più recente; ``finished``: l'ultima finita, che resta
    l'ultimo rapporto mentre la seguente è in coda, corre o è fallita."""
    mature = is_mature(check, facts)
    newest_state = None if newest is None else str(newest["stato"])
    last_run = newest if newest_state == "finito" else finished
    state: State
    decision = False
    if check.closed is not None:
        state = "failed" if check.closed.state == "failed" else "passed"
    elif mature is None or (check.run is not None and mature and not runs_read):
        # Senza il registro non si sa se una corsa c'è stata: non «maturo».
        state = "unknown"
    elif not mature:
        state = "waiting"
    elif newest_state == "in_corso":
        state = "running"
    elif check.run is None:
        # Senza una corsa il conteggio è già l'esito, se non serve una persona.
        state, decision = ("mature", True) if check.decision else ("passed", False)
    elif last_run is not None and last_run["outcome"] == "inconclusive":
        state, decision = "inconclusive", check.decision
    else:
        state, decision = "mature", check.decision and last_run is not None
    return CheckStatus(check, state, progress(check, facts), decision, last_run, newest_state)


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
    "NextStep",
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
