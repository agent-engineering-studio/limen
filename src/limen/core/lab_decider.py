"""Il decisore AI del laboratorio: la parte pura (migrazione 131).

Il job ``limen-lab-decider`` (``limen.lab_agents.decider``) prende le
decisioni che aspettavano una persona. Qui stanno le regole che non hanno
bisogno né del database né del modello:

- quali decisioni passate entrano nel prompt (:func:`select_memory`): le più
  pertinenti per tipo, pericolo e regione, e le ultime con un esito noto;
- il prompt (:func:`build_messages`) e la lettura della risposta
  (:func:`parse_verdict`), con la scelta prudente sotto la confidenza minima;
- l'esito di una decisione passata (:func:`outcome_of`).

I gate deterministici non stanno qui: sono quelli che esistono già (la revisione
di ``lab_review``, ``parameter_promotion.decide``, il ricontrollo delle
proposte), e il job li chiama prima di qualunque modello.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

SubjectKind = Literal["planner_proposal", "experiment", "parameter_version"]
Outcome = Literal["pending", "confirmed", "reverted"]

#: Le scelte ammesse per tipo di soggetto: la prima è quella positiva.
CHOICES: dict[str, tuple[str, str]] = {
    "planner_proposal": ("accept", "reject"),
    "experiment": ("go", "no_go"),
    "parameter_version": ("activate", "reject"),
}

#: L'attore di una decisione presa dal gate, senza modello.
GATE_ACTOR = "ai-decider:gate"
#: L'attore delle decisioni deterministiche del runner del laboratorio sui parametri.
RUNNER_ACTOR = "lab-runner:gate"


def actor(model: str | None) -> str:
    """``ai-decider:<modello>``; senza modello è il gate."""
    return f"ai-decider:{model}" if model else GATE_ACTOR


def prudent(kind: str) -> str:
    return CHOICES[kind][1]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Experiments(_Strict):
    max_age_days: int = Field(ge=1)
    max_metric_values: int = Field(ge=1)


class _Memory(_Strict):
    pool: int = Field(ge=1)
    relevant: int = Field(ge=0)
    recent: int = Field(ge=0)


class _Outcomes(_Strict):
    parameter_window_days: int = Field(ge=1)


class _Llm(_Strict):
    max_tokens: int = Field(ge=1)
    system: str


class DeciderConfig(_Strict):
    """``config/lab_decider.yaml``."""

    version: int
    max_llm_calls_per_run: int = Field(ge=0)
    min_confidence: float = Field(ge=0.0, le=1.0)
    experiments: _Experiments
    memory: _Memory
    outcomes: _Outcomes
    llm: _Llm


def read_config(text: str) -> DeciderConfig:
    return DeciderConfig.model_validate(yaml.safe_load(text))


@cache
def config() -> DeciderConfig:
    text = resources.files("limen.config").joinpath("lab_decider.yaml").read_text("utf-8")
    return read_config(text)


@dataclass(frozen=True, slots=True)
class Subject:
    """Ciò su cui si decide, con le prove che il modello vede."""

    kind: SubjectKind
    id: int
    label: str
    hazard: str | None = None
    region: str | None = None
    facts: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PastDecision:
    kind: str
    label: str
    hazard: str | None
    region: str | None
    decision: str
    rationale_it: str
    outcome: str
    outcome_note: str | None
    decided_at: datetime

    def as_prompt(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "subject": self.label,
            "hazard": self.hazard,
            "region": self.region,
            "decision": self.decision,
            "rationale_it": self.rationale_it,
            "outcome": self.outcome,
            "outcome_note": self.outcome_note,
            "decided_at": self.decided_at.date().isoformat(),
        }


def _relevance(p: PastDecision, s: Subject) -> int:
    score = 0
    if p.kind == s.kind:
        score += 1
    if s.hazard is not None and p.hazard == s.hazard:
        score += 2
    if s.region is not None and p.region == s.region:
        score += 2
    # Un esito noto insegna più di uno in attesa.
    if p.outcome != "pending":
        score += 1
    return score


def select_memory(
    past: Sequence[PastDecision], subject: Subject, cfg: DeciderConfig
) -> list[PastDecision]:
    """Le decisioni passate da mostrare al modello, senza doppioni.

    Prima le ``memory.relevant`` più pertinenti (stesso tipo, pericolo,
    regione; a pari merito la più recente), poi le ``memory.recent`` ultime con
    un esito noto, di qualunque soggetto."""
    newest = sorted(past, key=lambda p: p.decided_at, reverse=True)
    relevant = [
        p
        for p in sorted(newest, key=lambda p: _relevance(p, subject), reverse=True)
        if _relevance(p, subject) >= 2
    ][: cfg.memory.relevant]
    seen = {id(p) for p in relevant}
    known = [p for p in newest if p.outcome != "pending" and id(p) not in seen]
    return relevant + known[: cfg.memory.recent]


def build_messages(
    subject: Subject, memory: Sequence[PastDecision], cfg: DeciderConfig
) -> tuple[str, str]:
    """(system, user): il prompt del file di configurazione e il caso in JSON."""
    payload = {
        "subject": {
            "kind": subject.kind,
            "id": subject.id,
            "label": subject.label,
            "hazard": subject.hazard,
            "region": subject.region,
            "evidence": subject.facts,
        },
        "choices": list(CHOICES[subject.kind]),
        "past_decisions": [p.as_prompt() for p in memory],
    }
    return cfg.llm.system, json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


class InvalidVerdictError(ValueError):
    """La risposta del modello non è una decisione leggibile fra quelle ammesse."""


@dataclass(frozen=True, slots=True)
class Verdict:
    decision: str
    rationale_it: str
    confidence: float
    #: Vero se la scelta del modello era positiva ma sotto la confidenza minima.
    downgraded: bool = False


_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def parse_verdict(text: str, kind: str, cfg: DeciderConfig) -> Verdict:
    """La decisione del modello; sotto ``min_confidence`` una positiva diventa prudente."""
    found = _OBJECT.search(text or "")
    if found is None:
        raise InvalidVerdictError("nessun oggetto JSON nella risposta")
    try:
        data = json.loads(found.group(0))
    except json.JSONDecodeError as exc:
        raise InvalidVerdictError(f"JSON non valido: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidVerdictError("la risposta non è un oggetto")
    decision = str(data.get("decision", "")).strip().lower().replace("-", "_")
    if decision not in CHOICES[kind]:
        raise InvalidVerdictError(f"decisione {decision!r} non ammessa per {kind}")
    rationale = str(data.get("rationale_it", "")).strip()
    if not rationale:
        raise InvalidVerdictError("manca il perché")
    raw = data.get("confidence")
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not 0.0 <= raw <= 1.0:
        raise InvalidVerdictError(f"confidenza {raw!r} fuori da [0, 1]")
    confidence = float(raw)
    if decision == CHOICES[kind][0] and confidence < cfg.min_confidence:
        return Verdict(
            prudent(kind),
            f"{rationale} [Confidenza {confidence:.2f} sotto {cfg.min_confidence:.2f}: "
            "scelta prudente.]",
            confidence,
            downgraded=True,
        )
    return Verdict(decision, rationale, confidence)


@dataclass(frozen=True, slots=True)
class OutcomeInput:
    """Lo stato di oggi del soggetto di una decisione in attesa d'esito."""

    kind: str
    decision: str
    decided_at: datetime
    #: Versione di parametri: lo stato, la fine e i motivi dell'ultimo rollback.
    version_status: str | None = None
    version_ended_at: datetime | None = None
    rollback_reasons: Sequence[str] = ()
    #: Proposta accettata: la sua corsa, il suo stato, la decisione GO/NO-GO e
    #: se le metriche dichiarano un gate.
    experiment_decision: str | None = None
    experiment_id: int | None = None
    experiment_state: str | None = None
    experiment_has_gate: bool = False


def outcome_of(
    item: OutcomeInput, *, now: datetime, cfg: DeciderConfig
) -> tuple[Outcome, str] | None:
    """L'esito di una decisione; ``None`` finché non si sa.

    - versione attivata: rollback ⇒ ``reverted``; ``parameter_window_days``
      senza rollback (ancora attiva, o sostituita da un'altra attivazione) ⇒
      ``confirmed``;
    - proposta accettata: la sua corsa GO ⇒ ``confirmed``, NO-GO ⇒ ``reverted``;
      una corsa fallita o annullata ⇒ ``reverted``; una misura senza gate (che
      non chiede GO/NO-GO) finita ⇒ ``confirmed``. Mai ``reverted`` per non
      avere un gate.
    """
    if item.kind == "parameter_version" and item.decision == "activate":
        if item.version_status == "rolled_back":
            why = "; ".join(item.rollback_reasons) or "senza motivi registrati"
            return "reverted", f"rollback: {why}"
        window = timedelta(days=cfg.outcomes.parameter_window_days)
        if item.version_status == "retired":
            return "confirmed", "sostituita da un'attivazione successiva, senza rollback"
        if item.version_status == "active" and now - item.decided_at >= window:
            return (
                "confirmed",
                f"attiva da {cfg.outcomes.parameter_window_days} giorni senza rollback",
            )
        return None
    if item.kind == "planner_proposal" and item.decision == "accept":
        if item.experiment_decision == "GO":
            return "confirmed", f"esperimento {item.experiment_id}: GO"
        if item.experiment_decision == "NO-GO":
            return "reverted", f"esperimento {item.experiment_id}: NO-GO"
        if item.experiment_state in ("fallito", "annullato"):
            return "reverted", f"esperimento {item.experiment_id}: {item.experiment_state}"
        if item.experiment_state == "finito" and not item.experiment_has_gate:
            return "confirmed", f"esperimento {item.experiment_id}: misura finita, senza gate"
    return None


__all__ = [
    "CHOICES",
    "GATE_ACTOR",
    "RUNNER_ACTOR",
    "DeciderConfig",
    "InvalidVerdictError",
    "Outcome",
    "OutcomeInput",
    "PastDecision",
    "Subject",
    "SubjectKind",
    "Verdict",
    "actor",
    "build_messages",
    "config",
    "outcome_of",
    "parse_verdict",
    "prudent",
    "read_config",
    "select_memory",
]
