"""La promozione controllata dei parametri del laboratorio (#880). Puro.

Tre ruoli distinti:

- **proposta**: il laboratorio (una ricerca come ``tune-alert-rule``) propone
  una versione di parametri con il verdetto del gate del benchmark;
- **validazione**: questo modulo dice, in modo deterministico, se la proposta
  può diventare attiva e perché no;
- **autorizzazione**: ``LAB__APPLY`` (o l'approvazione esplicita di un
  operatore con ``limen lab params approve``). Spento, ogni decisione è in
  prova: si registra cosa sarebbe successo, non si attiva niente.

Con ``ALERT__LEVEL=comune`` una versione attiva decide l'allerta pubblica
per comune (ADR «Il livello d'allerta per comune» in docs/architecture.md).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from limen.core.benchmark import protocollo
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds

Action = Literal["reject", "hold", "activate"]
Status = Literal["proposed", "rejected", "active", "retired", "rolled_back"]


class _IntRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    low: int
    high: int


class _FloatRange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    low: float
    high: float


#: Le aggregazioni che una versione attiva può portare all'allerta pubblica.
#: Solo ``day`` finché il valore aggregato dalla regola non è salvato e servito
#: (R35): oggi testo e numeri dell'allerta mostrano il valore del giorno, e con
#: ``max``/``mean``/``ewma`` l'allerta scatterebbe su un numero che non dice.
PUBLIC_AGGREGATIONS: frozenset[str] = frozenset({"day"})


class AlertRuleLimits(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aggregation: list[str] = Field(min_length=1)
    window_days: _IntRange
    decay: _FloatRange
    cutoff: _FloatRange

    @field_validator("aggregation")
    @classmethod
    def _only_public(cls, v: list[str]) -> list[str]:
        if extra := set(v) - PUBLIC_AGGREGATIONS:
            raise ValueError(
                f"aggregation {sorted(extra)} non ammessa: solo {sorted(PUBLIC_AGGREGATIONS)} "
                "finché il valore aggregato non è salvato e servito (R35)"
            )
        return v


class _Kinds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    alert_rule: AlertRuleLimits


class _Prospective(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_events: int = Field(ge=1)
    min_episodes: int = Field(ge=1)
    load_tolerance: float = Field(ge=0.0)


class _Rollback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lead_recall_drop: float = Field(ge=0.0, le=1.0)
    min_days: int = Field(ge=1)


class _Hazard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kinds: list[Literal["alert_rule"]]


class Policy(BaseModel):
    """``config/parameter_promotion.yaml``."""

    model_config = ConfigDict(extra="forbid")
    min_days_between_changes: int = Field(ge=0)
    kinds: _Kinds
    prospective: _Prospective
    rollback: _Rollback
    hazards: dict[HazardType, _Hazard]


@cache
def policy() -> Policy:
    text = resources.files("limen.config").joinpath("parameter_promotion.yaml").read_text("utf-8")
    return Policy.model_validate(yaml.safe_load(text))


def params_sha256(kind: str, params: Mapping[str, Any]) -> str:
    """L'impronta di una versione: tipo e parametri in JSON canonico."""
    canonical = json.dumps({"kind": kind, "params": params}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def cutoff_floor(hazard: HazardType, p: Policy) -> float:
    """Il limite inferiore del cutoff per il pericolo.

    Il più alto fra ``kinds.alert_rule.cutoff.low`` e il limite inferiore della
    classe Moderato del pericolo (``classes.moderate`` nel suo YAML): sotto,
    `latest_forecast` (che tiene da Moderato in su) non sa dire se un comune è
    sotto soglia, e la previsione per comune inventerebbe dei calmi.
    """
    moderate = load_hazard_thresholds(hazard).classes.moderate.lo
    return max(p.kinds.alert_rule.cutoff.low, moderate)


def check_limits(
    kind: str, params: Mapping[str, Any], p: Policy, *, hazard: HazardType | str
) -> list[str]:
    """Le violazioni dei limiti tipizzati; vuota se la proposta è dentro."""
    if kind != "alert_rule":
        return [f"tipo di parametri sconosciuto: {kind}"]
    try:
        hz = HazardType(hazard)
    except ValueError:
        return [f"pericolo sconosciuto: {hazard}"]
    lim = p.kinds.alert_rule
    out: list[str] = []
    expected = {"aggregation", "window_days", "decay"}
    if not expected <= set(params) or not set(params) <= expected | {"cutoff"}:
        return [f"parametri attesi {sorted(expected)} (+ cutoff), ricevuti {sorted(params)}"]
    if params["aggregation"] not in lim.aggregation or (
        params["aggregation"] not in PUBLIC_AGGREGATIONS
    ):
        out.append(f"aggregation {params['aggregation']!r} non ammessa")
    w = params["window_days"]
    if (
        isinstance(w, bool)
        or not isinstance(w, int)
        or not lim.window_days.low <= w <= lim.window_days.high
    ):
        out.append(f"window_days {w!r} fuori da [{lim.window_days.low}, {lim.window_days.high}]")
    d = params["decay"]
    if (
        isinstance(d, bool)
        or not isinstance(d, int | float)
        or not lim.decay.low <= float(d) <= lim.decay.high
    ):
        out.append(f"decay {d!r} fuori da [{lim.decay.low}, {lim.decay.high}]")
    if "cutoff" in params:
        c = params["cutoff"]
        low = cutoff_floor(hz, p)
        if (
            isinstance(c, bool)
            or not isinstance(c, int | float)
            or not low <= float(c) <= lim.cutoff.high
        ):
            out.append(f"cutoff {c!r} fuori da [{low}, {lim.cutoff.high}]")
    return out


@dataclass(frozen=True, slots=True)
class LimitRow:
    """Un limite tipizzato effettivo, come lo legge ``lab_params_activate`` (migrazione 135)."""

    hazard: str
    kind: str
    key: str
    value_type: Literal["integer", "number", "choice"]
    low: float | None
    high: float | None
    choices: tuple[str, ...] | None
    required: bool


def limit_rows(p: Policy) -> list[LimitRow]:
    """I limiti dello YAML per ogni pericolo e tipo ammesso, già risolti per pericolo.

    Gli stessi di :func:`check_limits`: il database li ricontrolla
    all'attivazione, così un client che salta il Python non attiva niente
    fuori da qui. Il pavimento della soglia è :func:`cutoff_floor`."""
    lim = p.kinds.alert_rule
    choices = tuple(a for a in lim.aggregation if a in PUBLIC_AGGREGATIONS)
    out: list[LimitRow] = []
    for hazard, hz in sorted(p.hazards.items()):
        for kind in hz.kinds:
            h = hazard.value
            out += [
                LimitRow(h, kind, "aggregation", "choice", None, None, choices, True),
                LimitRow(
                    h,
                    kind,
                    "window_days",
                    "integer",
                    lim.window_days.low,
                    lim.window_days.high,
                    None,
                    True,
                ),
                LimitRow(h, kind, "decay", "number", lim.decay.low, lim.decay.high, None, True),
                LimitRow(
                    h,
                    kind,
                    "cutoff",
                    "number",
                    cutoff_floor(hazard, p),
                    lim.cutoff.high,
                    None,
                    False,
                ),
            ]
    return out


@dataclass(frozen=True, slots=True)
class Proposal:
    hazard: str
    kind: str
    params: Mapping[str, Any]
    #: L'esito del gate del benchmark sul periodo di prova: GO, NO_GO,
    #: INDETERMINATE; ``None`` se la proposta non ne ha uno.
    gate_outcome: str | None
    proposed_at: datetime


@dataclass(frozen=True, slots=True)
class ProspectiveEvidence:
    """La versione proposta misurata in ombra sul periodo sigillato, dopo la proposta."""

    events: int
    episodes: int
    #: Recall con anticipo dimostrato della versione proposta e del riferimento:
    #: la versione attiva, o la regola di oggi se non ce n'è. Sempre misurato
    #: sugli stessi giorni, se no il confronto non vale.
    lead_recall: float | None
    reference_lead_recall: float | None
    load: float | None
    #: Il carico del riferimento sugli stessi comuni-giorno.
    reference_load: float | None
    measured_from: datetime


@dataclass(frozen=True, slots=True)
class Decision:
    action: Action
    reasons: tuple[str, ...]
    #: Vero se l'interruttore era spento: la decisione è registrata, non eseguita.
    dry_run: bool
    checks: Mapping[str, bool | None] = field(default_factory=dict)


def decide(
    proposal: Proposal,
    *,
    active_params: Mapping[str, Any] | None,
    last_change_at: datetime | None,
    evidence: ProspectiveEvidence | None,
    apply_switch: bool,
    now: datetime,
    p: Policy,
) -> Decision:
    """Se la proposta può diventare attiva: reject (mai), hold (non ancora), activate.

    Un controllo che non si può misurare non è superato: dà hold, mai activate.
    """
    try:
        hz = p.hazards.get(HazardType(proposal.hazard))
    except ValueError:
        hz = None
    if hz is None or proposal.kind not in hz.kinds:
        return Decision(
            "reject", (f"{proposal.kind} non ammesso per {proposal.hazard}",), not apply_switch
        )
    if violations := check_limits(proposal.kind, proposal.params, p, hazard=proposal.hazard):
        return Decision("reject", tuple(violations), not apply_switch)
    if active_params is not None and dict(active_params) == dict(proposal.params):
        return Decision("reject", ("uguale alla versione attiva",), not apply_switch)
    checks: dict[str, bool | None] = {
        "gate": None
        if proposal.gate_outcome in (None, "INDETERMINATE")
        else proposal.gate_outcome == "GO",
        "cadence": True
        if last_change_at is None
        else now - last_change_at >= timedelta(days=p.min_days_between_changes),
    }
    if (
        evidence is None
        or evidence.measured_from < proposal.proposed_at
        or evidence.events < p.prospective.min_events
        or evidence.episodes < p.prospective.min_episodes
    ):
        checks["prospective"] = None
    elif (
        evidence.lead_recall is None
        or evidence.reference_lead_recall is None
        or evidence.reference_load is None
    ):
        # Senza una delle due recall, o senza il carico del riferimento, il
        # confronto non si fa: non è superato.
        checks["prospective"] = None
    else:
        max_load = protocollo().carico_massimo
        ok_load = evidence.load is not None and evidence.load <= max_load + 1e-9
        if not ok_load or evidence.lead_recall < evidence.reference_lead_recall:
            checks["prospective"] = False
        elif (
            evidence.load is not None
            and evidence.load > evidence.reference_load * (1 + p.prospective.load_tolerance) + 1e-9
        ):
            # Più recall comprata con più allerte del riferimento: non è un
            # peggioramento da rifiutare, ma nemmeno un guadagno provato.
            checks["prospective"] = None
        elif evidence.lead_recall == evidence.reference_lead_recall and not (
            evidence.load is not None and evidence.load < evidence.reference_load
        ):
            # Stessa recall a carico non minore (anche 0 contro 0): nessun
            # guadagno da attivare.
            checks["prospective"] = None
        else:
            checks["prospective"] = True
    if checks["gate"] is False or checks["prospective"] is False:
        failed = tuple(k for k, v in checks.items() if v is False)
        return Decision("reject", failed, not apply_switch, checks)
    pending = tuple(k for k, v in checks.items() if v is not True)
    if pending:
        return Decision("hold", pending, not apply_switch, checks)
    return Decision("activate", (), not apply_switch, checks)


@dataclass(frozen=True, slots=True)
class Health:
    """La versione attiva misurata in ombra sul periodo sigillato."""

    events: int
    episodes: int
    lead_recall: float | None
    previous_lead_recall: float | None
    load: float | None
    previous_load: float | None
    days: int


def rollback_reasons(h: Health, p: Policy) -> list[str]:
    """Perché tornare indietro; vuota se la versione attiva regge.

    Prima di ``rollback.min_days`` giorni misurati non si controlla niente. Il
    carico si controlla sempre, dopo; la recall solo con abbastanza episodi, perché
    su pochi eventi una differenza è rumore."""
    out: list[str] = []
    if h.days < p.rollback.min_days:
        return out
    max_load = protocollo().carico_massimo
    # Un giorno di temporale che sovraccarica anche la precedente non è colpa
    # della versione: serve che sia peggiore di lei, oltre la tolleranza.
    worse_than_previous = h.previous_load is None or (
        h.load is not None and h.load > h.previous_load * (1 + p.prospective.load_tolerance) + 1e-9
    )
    if h.load is not None and h.load > max_load + 1e-9 and worse_than_previous:
        out.append(f"carico {h.load:.1%} oltre {max_load:.0%}")
    enough = h.events >= p.prospective.min_events and h.episodes >= p.prospective.min_episodes
    if (
        enough
        and h.lead_recall is not None
        and h.previous_lead_recall is not None
        and h.lead_recall < h.previous_lead_recall - p.rollback.lead_recall_drop
    ):
        out.append(
            f"recall con anticipo {h.lead_recall:.1%} sotto la versione precedente "
            f"({h.previous_lead_recall:.1%}) di più di {p.rollback.lead_recall_drop:.0%}"
        )
    return out


__all__ = [
    "PUBLIC_AGGREGATIONS",
    "Action",
    "Decision",
    "Health",
    "LimitRow",
    "Policy",
    "Proposal",
    "ProspectiveEvidence",
    "Status",
    "check_limits",
    "cutoff_floor",
    "decide",
    "limit_rows",
    "params_sha256",
    "policy",
    "rollback_reasons",
]
