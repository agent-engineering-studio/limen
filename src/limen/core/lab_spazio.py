"""Lo spazio tipizzato dei parametri del laboratorio (#870). Puro.

``config/lab_spazio.yaml`` dice, per ogni comando di misura, quali variabili
accetta e con quali valori. :func:`controlla` lo applica: una variabile non
dichiarata, un valore fuori tipo o intervallo, una combinazione vietata sono
rifiutati con tutti i motivi insieme. :func:`planner_bounds` dà al planner AI
i soli parametri numerici che può proporre.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from functools import cache
from importlib import resources
from pathlib import PurePosixPath
from typing import Annotated, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    planner: bool = False
    unit: str | None = None


class DateTimeVar(_Base):
    type: Literal["datetime"]


class RegionVar(_Base):
    type: Literal["region"]


class EnumVar(_Base):
    type: Literal["enum"]
    values: tuple[str, ...] = Field(min_length=1)


class NumberVar(_Base):
    type: Literal["int", "float"]
    low: float
    high: float
    step: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not (math.isfinite(self.low) and math.isfinite(self.high) and self.low <= self.high):
            raise ValueError(f"intervallo non valido [{self.low}, {self.high}]")
        return self


class PatternVar(_Base):
    type: Literal["pattern"]
    regex: str

    @model_validator(mode="after")
    def _compiles(self) -> Self:
        re.compile(self.regex)
        if self.planner:
            raise ValueError("il planner propone solo numeri, non pattern")
        return self


class PathVar(_Base):
    type: Literal["path"]
    roots: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _operator_only(self) -> Self:
        if self.planner:
            raise ValueError("il planner non sceglie percorsi")
        return self


Variable = Annotated[
    DateTimeVar | RegionVar | EnumVar | NumberVar | PatternVar | PathVar,
    Field(discriminator="type"),
]


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    order: tuple[str, str] | None = None
    when: dict[str, str] | None = None
    when_not: dict[str, str] | None = None
    require: tuple[str, ...] = ()
    forbid: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        conditional = self.when is not None or self.when_not is not None
        if (self.order is None) == (not conditional):
            raise ValueError("una regola è `order` oppure `when`/`when_not`, non tutte e due")
        if conditional and not (self.require or self.forbid):
            raise ValueError("una regola `when` vuole `require` o `forbid`")
        return self

    def names(self) -> set[str]:
        out = set(self.order or ()) | set(self.require) | set(self.forbid)
        return out | set(self.when or {}) | set(self.when_not or {})


class CommandSpace(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    variables: dict[str, Variable]
    defaults: dict[str, str] = Field(default_factory=dict)
    rules: tuple[Rule, ...] = ()

    @model_validator(mode="after")
    def _known(self) -> Self:
        for rule in self.rules:
            unknown = rule.names() - set(self.variables)
            if unknown:
                raise ValueError(f"regola su variabili non dichiarate: {sorted(unknown)}")
        unknown = set(self.defaults) - set(self.variables)
        if unknown:
            raise ValueError(f"default di variabili non dichiarate: {sorted(unknown)}")
        return self


class Space(BaseModel):
    """``config/lab_spazio.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: int = Field(ge=1)
    commands: dict[str, CommandSpace]


_REGION = re.compile(r"^it-[a-z]+(-[a-z]+)*$")


def _text() -> str:
    return resources.files("limen.config").joinpath("lab_spazio.yaml").read_text("utf-8")


@cache
def space() -> Space:
    return Space.model_validate(yaml.safe_load(_text()))


@cache
def space_sha256() -> str:
    """L'impronta dello spazio: va nel manifest di ogni proposta del planner."""
    return hashlib.sha256(_text().encode("utf-8")).hexdigest()


def _datetime(raw: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _number(raw: str, v: NumberVar) -> str | None:
    try:
        x = float(raw)
    except ValueError:
        return "non è un numero"
    if not math.isfinite(x):
        return "non è un numero finito"
    if v.type == "int" and not x.is_integer():
        return "non è un intero"
    if not v.low <= x <= v.high:
        return f"fuori da [{v.low:g}, {v.high:g}]"
    if v.step is not None:
        k = (x - v.low) / v.step
        if abs(k - round(k)) > 1e-6:
            return f"non è sul passo {v.step:g} da {v.low:g}"
    return None


def _value_error(raw: str, v: Variable) -> str | None:
    """Perché il valore non va bene; ``None`` se va bene."""
    raw = raw.strip()
    if isinstance(v, DateTimeVar):
        return None if _datetime(raw) else "non è una data ISO"
    if isinstance(v, RegionVar):
        return None if _REGION.match(raw) else "non è una regione (it-<nome>)"
    if isinstance(v, EnumVar):
        return None if raw in v.values else f"ammessi {list(v.values)}"
    if isinstance(v, NumberVar):
        return _number(raw, v)
    if isinstance(v, PatternVar):
        return None if re.fullmatch(v.regex, raw) else "formato non riconosciuto"
    parts = PurePosixPath(raw).parts
    if ".." in parts or not raw.startswith(v.roots):
        return f"percorso fuori da {list(v.roots)}"
    return None


def controlla(comando: str, parametri: Mapping[str, str]) -> list[str]:
    """Le violazioni dello spazio; vuota se la corsa ci sta.

    Un comando senza voce nello spazio non accetta variabili."""
    cmd = space().commands.get(comando)
    if cmd is None:
        return [f"{comando} non accetta variabili: {sorted(parametri)}"] if parametri else []
    errors: list[str] = []
    for name in sorted(parametri):
        v = cmd.variables.get(name)
        if v is None:
            errors.append(f"{name}: non è nello spazio di {comando}")
            continue
        why = _value_error(parametri[name], v)
        if why:
            errors.append(f"{name}={parametri[name]!r}: {why}")
    if errors:
        return errors
    effective = {**cmd.defaults, **{k: v.strip() for k, v in parametri.items()}}
    for rule in cmd.rules:
        if rule.order is not None:
            a, b = rule.order
            if a in parametri and b in parametri:
                da, db = _datetime(parametri[a]), _datetime(parametri[b])
                if da is not None and db is not None and not da < db:
                    errors.append(f"{a} deve venire prima di {b}")
            continue
        applies = all(effective.get(k) == v for k, v in (rule.when or {}).items()) and all(
            effective.get(k) != v for k, v in (rule.when_not or {}).items()
        )
        if not applies:
            continue
        cond = rule.when or {f"non {k}": v for k, v in (rule.when_not or {}).items()}
        for name in rule.require:
            if not parametri.get(name, "").strip():
                errors.append(f"con {cond} serve {name}")
        for name, banned in rule.forbid.items():
            if effective.get(name) in banned:
                errors.append(f"con {cond} {name} non può valere {effective.get(name)}")
    return errors


def planner_bounds(comando: str) -> dict[str, tuple[float, float]]:
    """I parametri numerici che il planner può proporre per ``comando``, con i limiti."""
    cmd = space().commands.get(comando)
    if cmd is None:
        return {}
    return {
        name: (v.low, v.high)
        for name, v in cmd.variables.items()
        if isinstance(v, NumberVar) and v.planner
    }


def format_number(name: str, comando: str, x: float) -> str:
    """Un numero proposto come stringa d'ambiente: intero se il tipo è ``int``."""
    v = space().commands[comando].variables[name]
    if isinstance(v, NumberVar) and v.type == "int":
        return str(round(x))
    return f"{x:g}"


__all__ = [
    "CommandSpace",
    "Space",
    "controlla",
    "format_number",
    "planner_bounds",
    "space",
    "space_sha256",
]
