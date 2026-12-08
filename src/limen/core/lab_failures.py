"""Dagli errori di Limen alle ipotesi del laboratorio (#875). Puro.

``limen failure-report`` (#832) dà a ogni evento mancato e a ogni allerta
senza evento noto una causa deterministica. Qui quei casi diventano ipotesi
di ricerca:

1. :func:`group_failures` li raggruppa per (tipo, pericolo, regione, causa);
2. :func:`rank` li ordina per conteggio per gravità
   (``config/lab_failure_hypotheses.yaml``);
3. :func:`hypotheses` mappa la causa dominante di ogni gruppo sulla misura
   candidata della stessa tabella: un backtest del laboratorio, già validato
   contro ``core/lab.valida`` e fuori dal periodo sigillato, o un compito per
   l'operatore.

Nessuna ipotesi entra in coda da qui: la coda è di ``limen lab
propose-from-failures --enqueue``, attraverso ``lab_proposte`` e i tetti del
planner. Nessun LLM, e niente che tocchi un punteggio o uno YAML dei pericoli.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.failure_intelligence import CAUSE_LABELS_IT, Cause
from limen.core.lab import COMANDI, ParametriNonValidiError, identita, valida
from limen.core.lab_broker import BrokeredRun, PlannerPolicy, kinds_for, last_day_before
from limen.core.lab_spazio import window_value
from limen.core.models.hazard import HazardType

#: Chi propone, nel campo ``modello`` di ``lab_proposte``: nessun modello.
SOURCE = "failure-intelligence"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Severity(_Strict):
    kinds: dict[str, float]
    classes: dict[str, float]
    default_class: float = Field(ge=0)


class CauseAction(_Strict):
    action: Literal["backtest", "task"]
    hypothesis: str = ""
    falsified_if: str = ""
    #: Le variabili di misura per pericolo, oltre a regione e finestra.
    parameters: dict[HazardType, dict[str, str]] = Field(default_factory=dict)
    task: str = ""

    @model_validator(mode="after")
    def _complete(self) -> Self:
        if self.action == "backtest" and not (
            self.parameters and self.hypothesis and self.falsified_if
        ):
            raise ValueError("un backtest vuole parameters, hypothesis e falsified_if")
        if self.action == "task" and not self.task:
            raise ValueError("un compito vuole il suo testo in task")
        return self


class FailurePolicy(_Strict):
    """``config/lab_failure_hypotheses.yaml``."""

    version: int = Field(ge=1)
    severity: Severity
    min_cases: int = Field(ge=1)
    max_proposals: int = Field(ge=1)
    max_evidence: int = Field(ge=1)
    window_pad_days: int = Field(ge=0)
    causes: dict[Cause, CauseAction]


def load_policy(text: str) -> FailurePolicy:
    return FailurePolicy.model_validate(yaml.safe_load(text))


@cache
def policy() -> FailurePolicy:
    text = (
        resources.files("limen.config").joinpath("lab_failure_hypotheses.yaml").read_text("utf-8")
    )
    return load_policy(text)


@dataclass(frozen=True, slots=True)
class FailureGroup:
    """I casi di un (tipo, pericolo, regione, causa)."""

    kind: str
    hazard: str
    region: str | None
    cause: str
    count: int
    #: Quanti casi per classe che contava; ``""`` per i casi senza classe.
    classes: dict[str, int] = field(default_factory=dict)
    cases: tuple[str, ...] = ()
    first_day: date | None = None
    last_day: date | None = None

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.hazard}:{self.region or '-'}:{self.cause}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "hazard": self.hazard,
            "region": self.region,
            "cause": self.cause,
            "count": self.count,
            "classes": dict(self.classes),
            "cases": list(self.cases),
            "first_day": self.first_day.isoformat() if self.first_day else None,
            "last_day": self.last_day.isoformat() if self.last_day else None,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> FailureGroup:
        return cls(
            kind=str(d["kind"]),
            hazard=str(d["hazard"]),
            region=d.get("region"),
            cause=str(d["cause"]),
            count=int(d["count"]),
            classes={str(k): int(v) for k, v in (d.get("classes") or {}).items()},
            cases=tuple(d.get("cases") or ()),
            first_day=date.fromisoformat(d["first_day"]) if d.get("first_day") else None,
            last_day=date.fromisoformat(d["last_day"]) if d.get("last_day") else None,
        )


def _cause(raw: str) -> Cause | None:
    """La causa del dossier, o ``None`` se è di una tassonomia che qui non c'è."""
    try:
        return Cause(raw)
    except ValueError:
        return None


def _label(raw: str) -> str:
    c = _cause(raw)
    return raw if c is None else CAUSE_LABELS_IT[c]


def _day(raw: Any) -> date | None:
    if not raw:
        return None
    return datetime.fromisoformat(str(raw).replace("Z", "+00:00")).date()


def group_failures(records: Iterable[Mapping[str, Any]], p: FailurePolicy) -> list[FailureGroup]:
    """I record del dossier di ``failure-report`` (``as_record``), per gruppo.

    Entrano solo i tipi con un peso in ``severity.kinds``: un evento colto non
    è un errore da spiegare."""
    buckets: dict[tuple[str, str, str | None, str], list[Mapping[str, Any]]] = {}
    for r in records:
        if r["kind"] not in p.severity.kinds:
            continue
        key = (str(r["kind"]), str(r["hazard"]), r.get("region"), str(r["cause"]))
        buckets.setdefault(key, []).append(r)
    out: list[FailureGroup] = []
    for (kind, hazard, region, cause), rows in sorted(
        buckets.items(), key=lambda kv: tuple(x or "" for x in kv[0])
    ):
        days = sorted(d for d in (_day(r.get("when")) for r in rows) if d is not None)
        out.append(
            FailureGroup(
                kind=kind,
                hazard=hazard,
                region=region,
                cause=cause,
                count=len(rows),
                classes=dict(Counter(str(r.get("target") or "") for r in rows)),
                cases=tuple(str(r["case"]) for r in rows),
                first_day=days[0] if days else None,
                last_day=days[-1] if days else None,
            )
        )
    return out


def severity(g: FailureGroup, p: FailurePolicy) -> float:
    """Conteggio per gravità: la somma, caso per caso, di peso del tipo per peso della classe."""
    kind_w = p.severity.kinds.get(g.kind, 0.0)
    return kind_w * sum(
        n * p.severity.classes.get(cls, p.severity.default_class) for cls, n in g.classes.items()
    )


def rank(groups: Iterable[FailureGroup], p: FailurePolicy) -> list[tuple[FailureGroup, float]]:
    """I gruppi dal più grave; a pari gravità il più numeroso, poi la chiave."""
    scored = [(g, severity(g, p)) for g in groups]
    return sorted(scored, key=lambda gs: (-gs[1], -gs[0].count, gs[0].key))


@dataclass(frozen=True, slots=True)
class Hypothesis:
    """Una proposta per un gruppo: la corsa, o il compito, o perché nessuno dei due."""

    group: FailureGroup
    score: float
    action: str
    statement: str
    falsified_if: str = ""
    run: BrokeredRun | None = None
    task: str | None = None
    reasons: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()

    def ipotesi(self) -> dict[str, Any]:
        """L'ipotesi come la registra ``lab_proposte``."""
        return {
            "id": self.group.key,
            "statement": self.statement,
            "mechanism": _label(self.group.cause),
            "falsified_if": self.falsified_if,
            "evidence": [{"ref": c, "claim": self.group.cause} for c in self.evidence],
            "source": SOURCE,
            "group": self.group.to_dict(),
            "score": self.score,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "group": self.group.to_dict(),
            "score": round(self.score, 3),
            "action": self.action,
            "statement": self.statement,
            "falsified_if": self.falsified_if,
            "run": None
            if self.run is None
            else {
                "nome": self.run.nome,
                "comando": self.run.comando,
                "hazard": self.run.hazard,
                "parametri": self.run.parametri,
                "identita": self.run.identita,
            },
            "task": self.task,
            "reasons": list(self.reasons),
            "evidence": list(self.evidence),
        }


def _window(
    g: FailureGroup,
    *,
    today: date,
    sealed_from: date | None,
    p: FailurePolicy,
    planner: PlannerPolicy,
) -> tuple[date, date] | str:
    """La finestra del backtest sui giorni del gruppo, o il motivo per cui non c'è."""
    if g.first_day is None or g.last_day is None:
        return "i casi non hanno una data"
    pad = timedelta(days=p.window_pad_days)
    limit = today - timedelta(days=1)
    if sealed_from is not None:
        limit = min(limit, last_day_before(sealed_from))
    end = min(g.last_day + pad, limit)
    start = max(g.first_day - pad, planner.earliest)
    if end < g.first_day:
        return f"i casi cadono dopo l'ultimo giorno rigiocabile ({limit})"
    if (end - start).days > planner.max_window_days:
        start = end - timedelta(days=planner.max_window_days)
    if start > end:
        return "nessuna finestra rigiocabile"
    return start, end


def _backtest(
    g: FailureGroup,
    action: CauseAction,
    *,
    today: date,
    sealed_from: date | None,
    p: FailurePolicy,
    planner: PlannerPolicy,
) -> BrokeredRun | list[str]:
    hazard = HazardType(g.hazard)
    extra = action.parameters.get(hazard)
    if extra is None:
        return [f"nessuna misura di «{g.cause}» per {g.hazard}"]
    comandi = list(kinds_for(g.hazard, planner).values())
    if not comandi:
        return [f"il planner non ha un backtest per {g.hazard}"]
    if g.region is None:
        return ["regione ignota: i casi non stanno in nessuna AOI"]
    if g.region not in planner.regions:
        return [f"regione non ammessa dal planner: {g.region}"]
    window = _window(g, today=today, sealed_from=sealed_from, p=p, planner=planner)
    if isinstance(window, str):
        return [window]
    start, end = window
    comando = comandi[0]
    rule = COMANDI[comando]
    assert rule.aoi is not None and rule.window is not None
    start_var, end_var = rule.window
    parametri = {
        **rule.obbligatorie,
        rule.aoi: g.region,
        start_var: window_value(comando, start_var, start, end=False),
        end_var: window_value(comando, end_var, end, end=True),
        **extra,
    }
    try:
        parametri = valida(comando, parametri, [])
    except ParametriNonValidiError as exc:
        return [str(exc)]
    knobs = ", ".join(f"{k.split('_', 2)[-1]}={v}" for k, v in sorted(extra.items()))
    nome = f"errori · {g.cause} · {g.region} {start}→{end}" + (f" · {knobs}" if knobs else "")
    return BrokeredRun(
        g.hazard, comando, parametri, identita(comando, g.hazard, parametri, []), nome
    )


def hypotheses(
    groups: Iterable[FailureGroup],
    *,
    today: date,
    sealed_from: Mapping[str, date | None],
    p: FailurePolicy,
    planner: PlannerPolicy,
) -> list[Hypothesis]:
    """Le proposte per i gruppi più gravi, al più ``max_proposals``.

    Un gruppo sotto ``min_cases`` è aneddoto e resta fuori; una causa senza
    voce nella tabella dà una proposta senza azione, con il motivo."""
    out: list[Hypothesis] = []
    for g, score in rank(groups, p):
        if len(out) >= p.max_proposals:
            break
        if g.count < p.min_cases:
            continue
        evidence = g.cases[: p.max_evidence]
        cause = _cause(g.cause)
        action = None if cause is None else p.causes.get(cause)
        if action is None:
            out.append(
                Hypothesis(
                    g,
                    score,
                    "none",
                    _label(g.cause),
                    reasons=(f"causa senza misura nella tabella: {g.cause}",),
                    evidence=evidence,
                )
            )
            continue
        if action.action == "task":
            out.append(
                Hypothesis(g, score, "task", action.task, task=action.task, evidence=evidence)
            )
            continue
        built = _backtest(
            g,
            action,
            today=today,
            sealed_from=sealed_from.get(g.hazard),
            p=p,
            planner=planner,
        )
        if isinstance(built, BrokeredRun):
            out.append(
                Hypothesis(
                    g,
                    score,
                    "backtest",
                    action.hypothesis,
                    action.falsified_if,
                    run=built,
                    evidence=evidence,
                )
            )
        else:
            out.append(
                Hypothesis(
                    g,
                    score,
                    "backtest",
                    action.hypothesis,
                    action.falsified_if,
                    reasons=tuple(built),
                    evidence=evidence,
                )
            )
    return out


def metrics(records: Sequence[Mapping[str, Any]], p: FailurePolicy) -> dict[str, Any]:
    """Le metriche di ``failure-report`` che il laboratorio archivia: i
    conteggi e i gruppi, da cui ``propose-from-failures`` riparte."""
    counts = Counter((str(r["kind"]), str(r["hazard"]), str(r["cause"])) for r in records)
    return {
        "schema": "failure-report/1",
        "policy_version": p.version,
        "cases": len(records),
        "counts": [
            {"kind": k, "hazard": h, "cause": c, "n": n} for (k, h, c), n in sorted(counts.items())
        ],
        "groups": [g.to_dict() for g in group_failures(records, p)],
    }


__all__ = [
    "SOURCE",
    "CauseAction",
    "FailureGroup",
    "FailurePolicy",
    "Hypothesis",
    "group_failures",
    "hypotheses",
    "load_policy",
    "metrics",
    "policy",
    "rank",
    "severity",
]
