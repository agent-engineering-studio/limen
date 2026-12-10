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

from limen.core import lab_evidence
from limen.core.lab_maturity import within_hit_window

ROME = ZoneInfo("Europe/Rome")

Outcome = lab_evidence.Outcome


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProductionGate(_Strict):
    min_anticipated_share: float = Field(ge=0, le=1)
    max_load_share: float = Field(ge=0, le=1)
    load_horizon: Literal["plus24", "all"]
    # I pericoli per cui questo cancello esiste (#712 è delle frane): per gli
    # altri la verifica è una misura pura, senza GO/NO-GO.
    hazards: tuple[str, ...] = ()


class OutageRule(_Strict):
    caine_norm: float
    soil_factor: float
    min_share: float = Field(gt=0, le=1)


class NamedWindow(_Strict):
    """Una finestra con un nome: la ufficiale di #712 e la breve di #891 non sono la stessa."""

    label: str
    start: datetime
    end: datetime
    #: I giorni civili interi (Europe/Rome) da mostrare a parte vicino alla soglia.
    full_days: tuple[date, date] | None = None


class FaultyRun(_Strict):
    """Un'emissione provatamente guasta, da confrontare con e senza (sensibilità)."""

    started_at: datetime
    tolerance_minutes: int = Field(ge=0, le=120)
    reason: str


class ProductionCheck(_Strict):
    default_days: int = Field(ge=1, le=60)
    hit_window_hours: float = Field(gt=0)
    gate: ProductionGate
    min_verifiable_comuni: int = Field(ge=1)
    min_days: int = Field(ge=1)
    outage: dict[str, OutageRule] = Field(default_factory=dict)
    alert_level_days: int = Field(ge=1, le=30)
    windows: dict[str, NamedWindow] = Field(default_factory=dict)
    faulty_runs: tuple[FaultyRun, ...] = ()
    near_margin: float = Field(default=0.0, ge=0, le=1)
    alert_level_start: datetime | None = None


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


PairStatus = Literal["hit", "miss", "unverifiable"]
ComuneStatus = Literal["hit", "miss", "ambiguous", "unverifiable"]


@dataclass(frozen=True, slots=True)
class PairEvidence:
    """Un evento in uno dei suoi comuni, misurato sulle sole celle di quel comune.

    ``lead_hours`` è l'anticipo sopra lo sfondo, non arrotondato; ``None`` se
    nessuna corsa ha superato il fondo. ``reason`` dice perché una coppia non
    è verificabile."""

    slug: str
    istat_code: str
    esito: str
    lead_hours: float | None
    reason: str = ""


def pair_status(p: PairEvidence, hit_window_hours: float) -> PairStatus:
    """Preso, mancato o non verificabile, dalla sola evidenza locale.

    Preso = anticipato sopra lo sfondo entro la finestra. Una previsione ≥
    Moderato che non supera il fondo non è un anticipo; un «anticipata» senza
    un anticipo misurabile non si conta né preso né mancato."""
    if p.esito == "non_verificabile":
        return "unverifiable"
    if p.esito == "anticipata":
        if p.lead_hours is None:
            return "unverifiable"
        return "hit" if within_hit_window(p.lead_hours, hit_window_hours) else "miss"
    return "miss"


@dataclass(frozen=True, slots=True)
class ComuneSummary:
    """Un comune, una volta sola, con gli eventi che ci sono caduti."""

    istat_code: str
    status: ComuneStatus
    events: tuple[str, ...]


def comune_summaries(pairs: Iterable[PairEvidence], hit_window_hours: float) -> list[ComuneSummary]:
    """Le coppie raccolte per comune.

    Un comune è preso se ogni suo evento verificabile è preso, mancato se
    ogni suo evento verificabile è mancato, **ambiguo** se le prove
    discordano; senza eventi verificabili è non verificabile."""
    stati: dict[str, set[PairStatus]] = {}
    eventi: dict[str, list[str]] = {}
    for p in pairs:
        stati.setdefault(p.istat_code, set()).add(pair_status(p, hit_window_hours))
        eventi.setdefault(p.istat_code, []).append(p.slug)
    out: list[ComuneSummary] = []
    for c in sorted(stati):
        noti = stati[c] - {"unverifiable"}
        status: ComuneStatus
        if not noti:
            status = "unverifiable"
        elif noti == {"hit"}:
            status = "hit"
        elif noti == {"miss"}:
            status = "miss"
        else:
            status = "ambiguous"
        out.append(ComuneSummary(c, status, tuple(sorted(set(eventi[c])))))
    return out


@dataclass(frozen=True, slots=True)
class AnticipatedSummary:
    """La quota dei comuni presi, esatta, con l'intervallo dell'ambiguità.

    ``share`` = presi / (presi + mancati), senza i comuni ambigui; ``low`` li
    conta tutti mancati, ``high`` tutti presi: sono le due ipotesi estreme."""

    hits: int
    misses: int
    ambiguous: int
    unverifiable_comuni: int
    unattributable_events: int

    @property
    def denominator(self) -> int:
        return self.hits + self.misses + self.ambiguous

    @property
    def share(self) -> float | None:
        return _share(self.hits, self.hits + self.misses)

    @property
    def low(self) -> float | None:
        return _share(self.hits, self.denominator)

    @property
    def high(self) -> float | None:
        return _share(self.hits + self.ambiguous, self.denominator)


def anticipated_summary(
    comuni: Sequence[ComuneSummary], unattributable_events: int
) -> AnticipatedSummary:
    return AnticipatedSummary(
        hits=sum(c.status == "hit" for c in comuni),
        misses=sum(c.status == "miss" for c in comuni),
        ambiguous=sum(c.status == "ambiguous" for c in comuni),
        unverifiable_comuni=sum(c.status == "unverifiable" for c in comuni),
        unattributable_events=unattributable_events,
    )


def anticipated_criterion(a: AnticipatedSummary, cfg: ProductionCheck) -> lab_evidence.Criterion:
    """≥ soglia dei comuni presi, sui conti esatti e con l'intervallo dell'ambiguità.

    GO se anche l'ipotesi peggiore la supera, NO-GO se nemmeno la migliore ci
    arriva; altrimenti l'ambiguità può cambiare il verdetto: ``inconclusive``."""
    thr = cfg.gate.min_anticipated_share
    if a.denominator < cfg.min_verifiable_comuni or a.low is None or a.high is None:
        return lab_evidence.Criterion(
            "anticipated",
            "inconclusive",
            f"{a.denominator} comuni verificabili (ne servono {cfg.min_verifiable_comuni})",
        )
    if a.low >= thr:
        return lab_evidence.Criterion("anticipated", "GO")
    if a.high < thr:
        return lab_evidence.Criterion(
            "anticipated",
            "NO-GO",
            f"presi {a.hits} su {a.denominator} ({a.high:.1%} anche con gli ambigui presi), "
            f"sotto l'{thr:.0%}",
        )
    return lab_evidence.Criterion(
        "anticipated",
        "inconclusive",
        f"{a.ambiguous} comuni ambigui: la quota sta fra {a.low:.1%} e {a.high:.1%}, "
        f"a cavallo dell'{thr:.0%}",
    )


@dataclass(frozen=True, slots=True)
class LoadCount:
    """Comuni-giorno ≥ Moderato su un insieme di giorni valutati, a un orizzonte."""

    horizon: int
    numerator: int
    denominator: int
    days: tuple[date, ...]

    @property
    def share(self) -> float | None:
        return _share(self.numerator, self.denominator)

    def as_dict(self) -> dict[str, Any]:
        return {
            "horizon": "all" if self.horizon == 0 else f"+{self.horizon}h",
            "numerator": self.numerator,
            "denominator": self.denominator,
            "days": len(self.days),
            "share": self.share,
        }


#: L'orizzonte che il gate legge: 0 è l'unione degli orizzonti.
GATE_HORIZON = {"plus24": 24, "all": 0}
#: Gli orizzonti di `limen-forecast-history`, oltre all'unione.
HORIZONS = (0, 24, 48, 72)


def load_on(
    comuni: int, per_day: Mapping[date, int], horizon: int, days: Iterable[date] | None = None
) -> LoadCount:
    """Il carico sui giorni valutati di ``per_day`` (tutti, o solo quelli in ``days``)."""
    scelti = sorted(per_day if days is None else set(per_day) & set(days))
    return LoadCount(
        horizon=horizon,
        numerator=sum(per_day[d] for d in scelti),
        denominator=comuni * len(scelti),
        days=tuple(scelti),
    )


def load_criterion(load: LoadCount, cfg: ProductionCheck) -> lab_evidence.Criterion:
    g = cfg.gate
    share = load.share
    if share is None or len(load.days) < cfg.min_days:
        return lab_evidence.Criterion(
            "load",
            "inconclusive",
            f"carico su {len(load.days)} giorni misurati (ne servono {cfg.min_days})",
        )
    if share > g.max_load_share:
        return lab_evidence.Criterion(
            "load",
            "NO-GO",
            f"carico {load.numerator}/{load.denominator} ({share:.1%}) "
            f"oltre il {g.max_load_share:.0%}",
        )
    return lab_evidence.Criterion("load", "GO")


def matches_faulty(started_at: datetime, rule: FaultyRun) -> bool:
    """La corsa è quella provatamente guasta del registro (entro la tolleranza)."""
    return abs(started_at - rule.started_at) <= timedelta(minutes=rule.tolerance_minutes)


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    reasons: tuple[str, ...] = field(default_factory=tuple)


def production_outcome(criteria: Sequence[lab_evidence.Criterion]) -> Verdict:
    """Il cancello di #712: i due criteri indipendenti, combinati.

    Un carico sopra il tetto su abbastanza giorni è NO-GO anche con pochi
    eventi; una quota presa sotto la soglia lo è solo con abbastanza comuni e
    se nemmeno l'ipotesi migliore sugli ambigui la salva. Quello che non si
    misura rende l'esito ``inconclusive``."""
    outcome, _ = lab_evidence.combine(criteria)
    # I motivi senza il nome del criterio, nell'ordine di sempre: NO-GO prima.
    falliti = [c.reason for c in criteria if c.outcome == "NO-GO"]
    ignoti = [c.reason for c in criteria if c.outcome == "inconclusive"]
    return Verdict(outcome, tuple(falliti + ignoti) if outcome != "GO" else ())


@dataclass(frozen=True, slots=True)
class AlertDay:
    """Un giorno del confronto per comune / per cella, all'orizzonte zero."""

    day: date
    measured: int
    comune_alerts: int
    cell_alerts: int


def alert_level_summary(
    days: Sequence[AlertDay], start_day: date | None, cfg: ProductionCheck
) -> dict[str, Any]:
    """Il confronto osservato fra allerta per comune e per cella (`ALERT__LEVEL`).

    Separato dal carico previsto: orizzonte zero, dagli stessi comuni-giorno
    misurati, dal primo giorno civile intero dopo il primo sweep valido
    (``start_day``, il giorno parziale prima della prova resta fuori). Servono
    ``alert_level_days`` giorni davvero misurati; sotto, l'esito è
    ``inconclusive`` e la raccomandazione «non misurato». Le notifiche del
    primo giro sono una stima, non si spedisce niente: i comuni in allerta
    nell'ultimo giorno misurato."""
    # I primi `alert_level_days` giorni misurati della prova, sempre gli stessi:
    # un giorno dopo un eventuale cambio di `ALERT__LEVEL` non entra.
    validi = [d for d in days if d.measured > 0 and (start_day is None or d.day >= start_day)][
        : cfg.alert_level_days
    ]
    measured = sum(d.measured for d in validi)
    comune = _share(sum(d.comune_alerts for d in validi), measured)
    cella = _share(sum(d.cell_alerts for d in validi), measured)
    enough = len(validi) >= cfg.alert_level_days
    return {
        "start_day": None if start_day is None else start_day.isoformat(),
        "days": len(validi),
        "days_required": cfg.alert_level_days,
        "measured": measured,
        "comune_alerts": sum(d.comune_alerts for d in validi),
        "cell_alerts": sum(d.cell_alerts for d in validi),
        "comune_share": comune,
        "cell_share": cella,
        "first_round_notifications": validi[-1].comune_alerts if validi else None,
        # Non un GO: dice solo se i giorni misurati bastano per il confronto.
        "status": "measured" if enough else "inconclusive",
        "recommendation": alert_level_recommendation(
            comune if enough else None, cfg.gate.max_load_share
        ),
        "authorised_change": False,
    }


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
    "GATE_HORIZON",
    "HORIZONS",
    "ROME",
    "AlertDay",
    "AnticipatedSummary",
    "CampaignFacts",
    "ChecksConfig",
    "ComuneSummary",
    "FaultyRun",
    "ForecastRun",
    "LoadCount",
    "NamedWindow",
    "OutageRule",
    "Outcome",
    "PairEvidence",
    "Verdict",
    "alert_level_recommendation",
    "alert_level_summary",
    "anticipated_criterion",
    "anticipated_summary",
    "campaign_comparisons",
    "campaign_summary",
    "comune_summaries",
    "config",
    "default_window",
    "is_outage",
    "load_criterion",
    "load_on",
    "matches_faulty",
    "pair_status",
    "planner_summary",
    "production_outcome",
    "target_days",
    "window_days",
]
