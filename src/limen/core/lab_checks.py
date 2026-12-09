"""I controlli programmati del laboratorio (#891, #870, #876). Puro.

Le soglie sono in ``config/lab_checks.yaml``; qui stanno solo le regole che
trasformano i conti in un esito: ``GO``, ``NO-GO`` o ``inconclusive``. Un
numero che manca è «non misurato», mai zero: dove serve, l'esito è
``inconclusive`` con il motivo.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core import lab_evidence, lab_maturity

ROME = ZoneInfo("Europe/Rome")

Outcome = lab_evidence.Outcome


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProductionGate(_Strict):
    min_anticipated_share: float = Field(ge=0, le=1)
    max_load_share: float = Field(ge=0, le=1)
    load_horizon: Literal["plus24", "all"]


class OutageRule(_Strict):
    caine_norm: float
    soil_factor: float
    min_share: float = Field(gt=0, le=1)


class ProductionCheck(_Strict):
    default_days: int = Field(ge=1, le=60)
    hit_window_hours: float = Field(gt=0)
    gate: ProductionGate
    min_verifiable_comuni: int = Field(ge=1)
    min_days: int = Field(ge=1)
    outage: dict[str, OutageRule] = Field(default_factory=dict)
    alert_level_days: int = Field(ge=1, le=30)


class PlannerReport(_Strict):
    min_ok_sessions: int = Field(ge=1)
    max_violation_share: float = Field(ge=0, le=1)


class CampaignReport(_Strict):
    quality_tolerance: float = Field(ge=0, le=1)


class ChecksConfig(_Strict):
    version: int
    production_check: ProductionCheck
    planner_report: PlannerReport
    campaign_report: CampaignReport


def config_path() -> Path:
    """Il file della configurazione, per la sua versione nel blocco ``evidence``."""
    return Path(str(resources.files("limen.config").joinpath("lab_checks.yaml")))


@cache
def config() -> ChecksConfig:
    text = resources.files("limen.config").joinpath("lab_checks.yaml").read_text("utf-8")
    return ChecksConfig.model_validate(yaml.safe_load(text))


def _share(num: int, den: int) -> float | None:
    return num / den if den else None


# ---------------------------------------------------------------- produzione


def default_window(now: datetime, days: int) -> tuple[datetime, datetime]:
    """Gli ultimi ``days`` giorni civili interi (Europe/Rome) fino alla mezzanotte di oggi."""
    oggi = now.astimezone(ROME).date()
    fine = datetime.combine(oggi, time.min, tzinfo=ROME)
    inizio = datetime.combine(oggi - timedelta(days=days), time.min, tzinfo=ROME)
    return inizio.astimezone(UTC), fine.astimezone(UTC)


def window_days(start: datetime, end: datetime) -> list[date]:
    """I giorni civili (Europe/Rome) che la finestra ``[start, end)`` tocca."""
    primo = start.astimezone(ROME).date()
    ultimo = (end - timedelta(microseconds=1)).astimezone(ROME).date()
    return [primo + timedelta(days=i) for i in range((ultimo - primo).days + 1)]


@dataclass(frozen=True, slots=True)
class ForecastRun:
    """Una corsa di ``limen-forecast-history`` con le sue righe del pericolo."""

    id: int
    started_at: datetime
    finished_at: datetime | None
    status: str
    rows: int
    neutral_rows: int


def is_outage(run: ForecastRun, rule: OutageRule | None) -> bool:
    """La corsa ha scritto (quasi) solo righe con la pioggia neutra e ``measured`` NULL."""
    if rule is None or run.rows == 0:
        return False
    return run.neutral_rows / run.rows >= rule.min_share


def target_days(started_at: datetime, horizons: Iterable[int] = (24, 48, 72)) -> set[date]:
    """I giorni civili (Europe/Rome) che una corsa guarda, come ``carico.sql``."""
    return {(started_at + timedelta(hours=h)).astimezone(ROME).date() for h in horizons}


@dataclass(frozen=True, slots=True)
class ComuneOutcome:
    """Un comune con almeno un evento verificabile nella finestra."""

    istat_code: str
    anticipated: bool


def comuni_outcomes(
    events: Iterable[tuple[Sequence[str], str, float | None]], hit_window_hours: float
) -> tuple[list[ComuneOutcome], int]:
    """(comuni verificabili con l'esito, eventi non verificabili).

    Un evento è ``(comuni, esito, anticipo sopra lo sfondo)``. Un comune è
    «preso» se almeno un suo evento è anticipato entro la finestra
    (``lab_maturity.is_hit``); un evento ``non_verificabile`` non entra nel
    denominatore, come in ``limen verifications-report``."""
    cfg = lab_maturity.MaturityConfig(hit_window_hours=hit_window_hours, levels=())
    presi: dict[str, bool] = {}
    non_verificabili = 0
    for comuni, esito, anticipo in events:
        if esito == "non_verificabile":
            non_verificabili += 1
            continue
        hit = lab_maturity.is_hit(lab_maturity.Outcome(esito, anticipo, None), cfg)
        for c in comuni:
            presi[c] = presi.get(c, False) or hit
    return [ComuneOutcome(c, presi[c]) for c in sorted(presi)], non_verificabili


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    reasons: tuple[str, ...] = field(default_factory=tuple)


def production_outcome(
    *,
    anticipated: int,
    verifiable: int,
    load_numerator: int,
    load_denominator: int,
    load_days: int,
    cfg: ProductionCheck,
) -> Verdict:
    """Il cancello di #712 sui numeri della produzione.

    Un carico sopra il tetto su abbastanza giorni è NO-GO anche con pochi
    eventi; una quota presa sotto la soglia lo è solo con abbastanza comuni.
    Quello che non si misura rende l'esito ``inconclusive``."""
    criteria = production_criteria(
        anticipated=anticipated,
        verifiable=verifiable,
        load_numerator=load_numerator,
        load_denominator=load_denominator,
        load_days=load_days,
        cfg=cfg,
    )
    outcome, _ = lab_evidence.combine(criteria)
    # I motivi senza il nome del criterio, nell'ordine di sempre: NO-GO prima.
    falliti = [c.reason for c in criteria if c.outcome == "NO-GO"]
    ignoti = [c.reason for c in criteria if c.outcome == "inconclusive"]
    return Verdict(outcome, tuple(falliti + ignoti) if outcome != "GO" else ())


def production_criteria(
    *,
    anticipated: int,
    verifiable: int,
    load_numerator: int,
    load_denominator: int,
    load_days: int,
    cfg: ProductionCheck,
) -> list[lab_evidence.Criterion]:
    """I due criteri indipendenti del cancello di #712, ciascuno con il suo esito."""
    g = cfg.gate
    load = _share(load_numerator, load_denominator)
    if load is None or load_days < cfg.min_days:
        carico = lab_evidence.Criterion(
            "load",
            "inconclusive",
            f"carico su {load_days} giorni misurati (ne servono {cfg.min_days})",
        )
    elif load > g.max_load_share:
        carico = lab_evidence.Criterion(
            "load", "NO-GO", f"carico {load:.1%} oltre il {g.max_load_share:.0%}"
        )
    else:
        carico = lab_evidence.Criterion("load", "GO")
    share = _share(anticipated, verifiable)
    if share is None or verifiable < cfg.min_verifiable_comuni:
        presi = lab_evidence.Criterion(
            "anticipated",
            "inconclusive",
            f"{verifiable} comuni verificabili (ne servono {cfg.min_verifiable_comuni})",
        )
    elif share < g.min_anticipated_share:
        presi = lab_evidence.Criterion(
            "anticipated",
            "NO-GO",
            f"presi {share:.1%} sotto l'{g.min_anticipated_share:.0%}",
        )
    else:
        presi = lab_evidence.Criterion("anticipated", "GO")
    return [carico, presi]


def alert_level_recommendation(comune_load: float | None, max_load: float) -> str:
    """``comune``, ``cell`` o ``non misurato``: solo una raccomandazione."""
    if comune_load is None:
        return "non misurato"
    return "comune" if comune_load <= max_load else "cell"


# ---------------------------------------------------------------- planner


def planner_summary(
    sessions: Sequence[Mapping[str, Any]],
    by_proposer: Sequence[Mapping[str, Any]],
    ai_decisions: Mapping[tuple[str, str], int],
    cfg: PlannerReport,
) -> dict[str, Any]:
    """Sessioni per esito, proposte e decisioni dell'AI, per proponente; e l'esito.

    ``sessions`` sono le righe di ``lab_planner_sessions``; ``by_proposer`` è
    ``lab_planner_sessions_repo.compare``; ``ai_decisions`` conta le decisioni
    del decisore AI sulle proposte per (proponente, decisione). «Utile» è una
    proposta accettata."""
    out: dict[str, Any] = {}
    for proposer in ("model", "baseline"):
        mine = [s for s in sessions if s["proposer"] == proposer]
        esiti: dict[str, int] = {}
        for s in mine:
            esiti[s["outcome"]] = esiti.get(s["outcome"], 0) + 1
        rows = [r for r in by_proposer if r["proposer"] == proposer]
        valid = sum(int(r["valid"]) for r in rows)
        accepted = sum(int(r["accepted"]) for r in rows)
        called = sum(n for o, n in esiti.items() if o != "skipped")
        out[proposer] = {
            "sessions": len(mine),
            "by_outcome": dict(sorted(esiti.items())),
            "requests": sum(int(s["requests"]) for s in mine),
            "registered": sum(int(s["registered"]) for s in mine),
            "rejected": sum(int(s["rejected"]) for s in mine),
            "duplicates": sum(int(s["duplicates"]) for s in mine),
            "over_cap": sum(int(s["over_cap"]) for s in mine),
            "contract_violations": esiti.get("fallback", 0),
            "violation_share": _share(esiti.get("fallback", 0), called),
            "valid_proposals": valid,
            "accepted": accepted,
            "acceptance_rate": _share(accepted, valid),
            "rejected_by_ai": sum(int(r["rejected_by_ai"]) for r in rows),
            "rejected_by_operator": sum(int(r["rejected_by_operator"]) for r in rows),
            "finished": sum(int(r["finished"]) for r in rows),
            "useful_go": sum(int(r["useful"]) for r in rows),
            "ai_decisions": {d: n for (p, d), n in sorted(ai_decisions.items()) if p == proposer},
        }
    out["verdict"] = _planner_verdict(out["model"], out["baseline"], cfg)
    return out


def _planner_verdict(
    model: Mapping[str, Any], baseline: Mapping[str, Any], cfg: PlannerReport
) -> dict[str, Any]:
    ok = int(model["by_outcome"].get("ok", 0))
    if ok < cfg.min_ok_sessions:
        return {
            "outcome": "inconclusive",
            "reasons": [
                f"{ok} sessioni del modello con esito ok: ne servono {cfg.min_ok_sessions}"
            ],
        }
    falliti: list[str] = []
    viol = model["violation_share"]
    if viol is not None and viol > cfg.max_violation_share:
        falliti.append(f"fuori contratto {viol:.0%} oltre il {cfg.max_violation_share:.0%}")
    m, b = model["acceptance_rate"], baseline["acceptance_rate"]
    if m is not None and b is not None and m < b:
        falliti.append(f"accettate {m:.0%} contro {b:.0%} della baseline")
    if falliti:
        return {"outcome": "NO-GO", "reasons": falliti}
    if m is None or b is None:
        return {
            "outcome": "inconclusive",
            "reasons": ["nessuna proposta valida da confrontare fra modello e baseline"],
        }
    return {"outcome": "GO", "reasons": [f"accettate {m:.0%} contro {b:.0%} della baseline"]}


# ---------------------------------------------------------------- campagne


#: Le ragioni di arresto che chiudono un candidato prima del gradino pieno.
EARLY_STOPS = frozenset({"pruned", "failed", "not_evaluable", "budget_exhausted", "not_scheduled"})


@dataclass(frozen=True, slots=True)
class CampaignFacts:
    id: int
    hazard: str
    knob: str
    strategy: str
    status: str
    budget_hours: float | None
    spent_hours: float
    lab_hours: float
    candidates: int
    stops: Mapping[str, str]
    selected: str | None
    selected_on: str | None
    score: float | None
    updated_at: datetime | None = None


def campaign_summary(c: CampaignFacts) -> dict[str, Any]:
    early = sorted(k for k, v in c.stops.items() if v in EARLY_STOPS)
    reasons: dict[str, int] = {}
    for v in c.stops.values():
        reasons[v] = reasons.get(v, 0) + 1
    return {
        "id": c.id,
        "hazard": c.hazard,
        "knob": c.knob,
        "strategy": c.strategy,
        "status": c.status,
        "budget_hours": c.budget_hours,
        "spent_hours": round(c.spent_hours, 2),
        "lab_hours": round(c.lab_hours, 2),
        "candidates": c.candidates,
        "stopped_early": len(early),
        "stop_reasons": dict(sorted(reasons.items())),
        "selected": c.selected,
        "selected_on": c.selected_on,
        "score": c.score,
    }


def campaign_comparisons(
    campaigns: Sequence[CampaignFacts], cfg: CampaignReport
) -> tuple[list[dict[str, Any]], Verdict]:
    """Halving contro random per (pericolo, manopola), sulle ultime finite di ciascuna.

    Una coppia senza le due campagne finite è ``inconclusive`` con l'avanzamento."""
    chiavi = sorted({(c.hazard, c.knob) for c in campaigns})
    confronti: list[dict[str, Any]] = []
    for hazard, knob in chiavi:
        mine = [c for c in campaigns if (c.hazard, c.knob) == (hazard, knob)]

        def ultima(strategy: str, mine: list[CampaignFacts] = mine) -> CampaignFacts | None:
            done = [c for c in mine if c.strategy == strategy and c.status == "done"]
            return max(done, key=lambda c: c.id, default=None)

        h, r = ultima("halving"), ultima("random")
        item: dict[str, Any] = {
            "hazard": hazard,
            "knob": knob,
            "halving": None if h is None else h.id,
            "random": None if r is None else r.id,
        }
        if h is None or r is None:
            item["outcome"] = "inconclusive"
            item["progress"] = [
                {
                    "id": c.id,
                    "strategy": c.strategy,
                    "status": c.status,
                    "spent_hours": round(c.spent_hours, 2),
                    "budget_hours": c.budget_hours,
                }
                for c in sorted(mine, key=lambda c: c.id)
            ]
        elif h.score is None or r.score is None:
            item["outcome"] = "inconclusive"
            item["reason"] = "una delle due campagne non ha un candidato scelto misurato"
        else:
            item.update(
                halving_score=h.score,
                random_score=r.score,
                halving_hours=round(h.lab_hours, 2),
                random_hours=round(r.lab_hours, 2),
                halving_spent=round(h.spent_hours, 2),
                random_spent=round(r.spent_hours, 2),
                outcome="GO" if h.score >= r.score - cfg.quality_tolerance else "NO-GO",
            )
        confronti.append(item)
    decisi = [c for c in confronti if c["outcome"] != "inconclusive"]
    if not decisi:
        return confronti, Verdict(
            "inconclusive", ("nessuna coppia halving/random finita sulla stessa manopola",)
        )
    if any(c["outcome"] == "NO-GO" for c in decisi):
        return confronti, Verdict(
            "NO-GO", tuple(f"{c['hazard']} {c['knob']}" for c in decisi if c["outcome"] == "NO-GO")
        )
    return confronti, Verdict("GO")


__all__ = [
    "EARLY_STOPS",
    "ROME",
    "CampaignFacts",
    "ChecksConfig",
    "ComuneOutcome",
    "ForecastRun",
    "OutageRule",
    "Outcome",
    "Verdict",
    "alert_level_recommendation",
    "campaign_comparisons",
    "campaign_summary",
    "comuni_outcomes",
    "config",
    "default_window",
    "is_outage",
    "planner_summary",
    "production_criteria",
    "production_outcome",
    "target_days",
    "window_days",
]
