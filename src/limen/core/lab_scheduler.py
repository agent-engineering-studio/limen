"""La scelta della prossima corsa del laboratorio (#876). Puro.

Il runner legge la coda e la storia recente, questo modulo decide: quali
corse sono pronte (prerequisiti finiti), con quale priorità effettiva (aging
e alternanza fra pericoli) e se c'è memoria per partire. Stessi ingressi,
stessa scelta.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Memory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    default_need_gb: float = Field(gt=0)
    margin_gb: float = Field(ge=0)
    wait_seconds: float = Field(gt=0)


class SchedulerPolicy(BaseModel):
    """``config/lab_scheduler.yaml``."""

    model_config = ConfigDict(extra="forbid")
    aging_per_day: float = Field(ge=0)
    fairness_weight: float = Field(ge=0)
    fairness_window_hours: float = Field(gt=0)
    max_interrupted_retries: int = Field(ge=0)
    memory: _Memory


@cache
def policy() -> SchedulerPolicy:
    text = resources.files("limen.config").joinpath("lab_scheduler.yaml").read_text("utf-8")
    return SchedulerPolicy.model_validate(yaml.safe_load(text))


@dataclass(frozen=True, slots=True)
class Candidate:
    id: int
    name: str
    hazard: str | None
    priority: int
    queued_at: datetime
    requires: tuple[str, ...] = ()


#: Lo stato di un nome della coda per i prerequisiti: ``finished`` se almeno
#: una corsa con quel nome è finita, ``pending`` se ce n'è una in coda o in
#: corso, ``dead`` se esistono solo corse fallite o annullate.
NameState = str


def name_states(rows: Iterable[tuple[str, str]]) -> dict[str, NameState]:
    """Da (nome, stato) delle righe a uno stato per nome."""
    seen: dict[str, set[str]] = {}
    for name, state in rows:
        seen.setdefault(name, set()).add(state)
    out: dict[str, NameState] = {}
    for name, states in seen.items():
        if "finito" in states:
            out[name] = "finished"
        elif states & {"in_coda", "in_corso"}:
            out[name] = "pending"
        else:
            out[name] = "dead"
    return out


def blocked_reason(c: Candidate, states: Mapping[str, NameState]) -> str | None:
    """Perché la corsa non può partire; ``None`` se i prerequisiti sono finiti."""
    for req in c.requires:
        s = states.get(req)
        if s == "finished":
            continue
        if s == "pending":
            return f"attende «{req}»"
        if s == "dead":
            return f"«{req}» è fallita o annullata"
        return f"«{req}» non è nel registro"
    return None


def hazard_shares(recent_seconds: Mapping[str | None, float]) -> dict[str | None, float]:
    """La quota di ogni pericolo nel tempo di calcolo recente."""
    total = sum(v for v in recent_seconds.values() if v > 0)
    if total <= 0:
        return {}
    return {h: max(v, 0.0) / total for h, v in recent_seconds.items()}


def effective_priority(
    c: Candidate, now: datetime, shares: Mapping[str | None, float], p: SchedulerPolicy
) -> float:
    days = max((now - c.queued_at).total_seconds(), 0.0) / 86400.0
    return c.priority + p.aging_per_day * days - p.fairness_weight * shares.get(c.hazard, 0.0)


@dataclass(frozen=True, slots=True)
class Choice:
    chosen: Candidate | None
    #: id → priorità effettiva delle corse pronte, id → motivo delle bloccate.
    scores: Mapping[int, float]
    blocked: Mapping[int, str]


def choose(
    candidates: Sequence[Candidate],
    *,
    states: Mapping[str, NameState],
    recent_seconds: Mapping[str | None, float],
    now: datetime,
    p: SchedulerPolicy,
) -> Choice:
    shares = hazard_shares(recent_seconds)
    blocked: dict[int, str] = {}
    scores: dict[int, float] = {}
    for c in candidates:
        reason = blocked_reason(c, states)
        if reason is None:
            scores[c.id] = effective_priority(c, now, shares, p)
        else:
            blocked[c.id] = reason
    ready = [c for c in candidates if c.id in scores]
    ready.sort(key=lambda c: (-scores[c.id], c.queued_at, c.id))
    return Choice(ready[0] if ready else None, scores, blocked)


def memory_need_gb(previous_peaks_gb: Iterable[float | None], p: SchedulerPolicy) -> float:
    """La memoria che la corsa chiede: il picco più alto già visto, o il default."""
    peaks = [x for x in previous_peaks_gb if x is not None and x > 0]
    return max(peaks) if peaks else p.memory.default_need_gb


def admit(
    need_gb: float,
    *,
    vm_available_gb: float | None,
    container_free_gb: float | None,
    p: SchedulerPolicy,
) -> tuple[bool, str | None]:
    """Se c'è memoria per partire. Una lettura mancante non blocca (fallback)."""
    want = need_gb + p.memory.margin_gb
    if vm_available_gb is not None and vm_available_gb < want:
        return False, f"VM: {vm_available_gb:.1f} GB liberi, servono {want:.1f}"
    if container_free_gb is not None and container_free_gb < want:
        return False, f"container: {container_free_gb:.1f} GB sotto il tetto, servono {want:.1f}"
    return True, None


def vm_available_gb(meminfo: str) -> float | None:
    """``MemAvailable`` da ``/proc/meminfo``, in GB."""
    for line in meminfo.splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) / 1024 / 1024
    return None


def container_free_gb(memory_max: str, memory_current: str) -> float | None:
    """Spazio sotto il tetto del cgroup v2; ``None`` senza tetto (``max``)."""
    if memory_max.strip() == "max":
        return None
    try:
        return (int(memory_max) - int(memory_current)) / 1024**3
    except ValueError:
        return None


def retry_interrupted(previous_interruptions: int, p: SchedulerPolicy) -> bool:
    """Se una corsa appena persa torna in coda: al più ``max_interrupted_retries`` volte."""
    return previous_interruptions < p.max_interrupted_retries


__all__ = [
    "Candidate",
    "Choice",
    "SchedulerPolicy",
    "admit",
    "blocked_reason",
    "choose",
    "container_free_gb",
    "effective_priority",
    "hazard_shares",
    "memory_need_gb",
    "name_states",
    "policy",
    "retry_interrupted",
    "vm_available_gb",
]
