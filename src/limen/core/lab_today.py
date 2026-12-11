"""La vista «Oggi» del laboratorio (#993): numeri pubblici, senza prove grezze.

Funzioni pure. Da ``evidence`` di una decisione escono solo chiavi numeriche
note (in whitelist) e lo stato dei controlli noti: mai testo libero, mai spesa,
mai i parametri. Un valore che manca è ``None`` («non misurato»), mai zero.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from limen.core import lab_maturity

#: Le voci del «prima e dopo», nell'ordine della risposta.
BEFORE_AFTER_KEYS = (
    "events",
    "episodes",
    "lead_recall",
    "reference_lead_recall",
    "load",
    "reference_load",
)

#: Le metriche (appiattite dal decisore, prefisso ``metriche.``) di un
#: esperimento che dicono lo stesso: regola di oggi (``baseline``) contro la
#: migliore trovata (``best``), da ``tune-alert-rule``; gli eventi del backtest.
_EXPERIMENT_METRICS = {
    "metriche.baseline.lead_recall": "reference_lead_recall",
    "metriche.baseline.load": "reference_load",
    "metriche.best.objectives.lead_recall": "lead_recall",
    "metriche.best.objectives.load": "load",
    "metriche.per_comune.eventi": "events",
    "metriche.episodi": "episodes",
}

#: I controlli che la vista sa raccontare: quelli della policy dei parametri
#: (``parameter_promotion.decide``) e le regole di ``config/lab_review.yaml``.
KNOWN_CHECKS = (
    "gate",
    "cadence",
    "prospective",
    "base_rate",
    "split_declared",
    "sealed_period",
    "sample_and_intervals",
    "truth_independence",
    "provenance",
    "alert_load",
    "decision_consistency",
)

_REVIEW_STATUS = {"pass": True, "fail": False}

ConfidenceLevel = Literal["low", "medium", "high"]

#: Il giorno di ``comune_alerts`` è quello italiano.
_ROME = ZoneInfo("Europe/Rome")


def _number(v: Any) -> float | int | None:
    """Un numero finito, o ``None``: un booleano o un testo non sono numeri."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def before_after(kind: str, evidence: Mapping[str, Any] | None) -> dict[str, float | int | None]:
    """I numeri «prima e dopo» di una decisione, dalle sole chiavi note."""
    out: dict[str, float | int | None] = dict.fromkeys(BEFORE_AFTER_KEYS)
    ev = evidence or {}
    if kind == "parameter_version":
        prospective = ev.get("prospective")
        if isinstance(prospective, Mapping):
            for k in BEFORE_AFTER_KEYS:
                out[k] = _number(prospective.get(k))
    elif kind == "experiment":
        metrics = ev.get("metrics")
        if isinstance(metrics, Mapping):
            for path, k in _EXPERIMENT_METRICS.items():
                out[k] = _number(metrics.get(path))
    return out


def checks(kind: str, evidence: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """I controlli noti con il loro esito: vero, falso, ``None`` (non ancora detto)."""
    ev = evidence or {}
    out: list[dict[str, Any]] = []
    if kind == "parameter_version":
        policy = ev.get("policy_checks")
        if isinstance(policy, Mapping):
            for k in ("gate", "cadence", "prospective"):
                if k in policy:
                    v = policy[k]
                    out.append({"id": k, "passed": v if isinstance(v, bool) else None})
    elif kind == "experiment":
        review = ev.get("review")
        if isinstance(review, list):
            for item in review:
                if not isinstance(item, Mapping):
                    continue
                rid, status = item.get("id"), item.get("status")
                if rid in KNOWN_CHECKS and status in _REVIEW_STATUS:
                    out.append({"id": rid, "passed": _REVIEW_STATUS[status]})
    return out


def confidence_level(confidence: float | None, min_confidence: float) -> ConfidenceLevel | None:
    """Tre livelli a parole: sotto la soglia del decisore, fino a metà strada
    fra la soglia e la certezza, oltre. ``None`` se la confidenza non c'è."""
    if confidence is None:
        return None
    if confidence < min_confidence:
        return "low"
    return "medium" if confidence < (min_confidence + 1.0) / 2 else "high"


def decision_summary(
    kind: str,
    evidence: Mapping[str, Any] | None,
    confidence: float | None,
    min_confidence: float,
) -> dict[str, Any]:
    """La proiezione pubblica di una decisione per la vista «Oggi»."""
    return {
        "before_after": before_after(kind, evidence),
        "checks": checks(kind, evidence),
        "confidence_level": confidence_level(confidence, min_confidence),
    }


def hazard_states(
    hazards: Sequence[str],
    versions: Iterable[Mapping[str, Any]],
    proposals: Iterable[Mapping[str, Any]],
    runs: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Per pericolo: la versione in servizio (o nessuna: regole di sempre) e i conti.

    ``approved`` = versioni attive; ``pending`` = versioni proposte e idee in
    attesa; ``trial`` = corse in coda o in corso."""
    vs, ps, rs = list(versions), list(proposals), list(runs)
    out: list[dict[str, Any]] = []
    for h in hazards:
        active = [v for v in vs if v.get("hazard") == h and v.get("status") == "active"]
        current = max(active, key=lambda v: str(v.get("activated_at") or ""), default=None)
        out.append(
            {
                "hazard": h,
                "active": None
                if current is None
                else {"id": current["id"], "activated_at": current.get("activated_at")},
                "approved": len(active),
                "pending": sum(
                    1 for v in vs if v.get("hazard") == h and v.get("status") == "proposed"
                )
                + sum(1 for p in ps if p.get("hazard") == h and p.get("state") == "proposta"),
                "trial": sum(
                    1
                    for r in rs
                    if r.get("hazard") == h and r.get("state") in ("in_coda", "in_corso")
                ),
            }
        )
    return out


def pipeline(
    versions: Iterable[Mapping[str, Any]],
    proposals: Iterable[Mapping[str, Any]],
    runs: Iterable[Mapping[str, Any]],
    *,
    observation_days: int,
    now: datetime,
) -> dict[str, int]:
    """Quante modifiche a ogni passaggio, adesso.

    Idea: proposte in attesa. Prova sul passato: corse in coda o in corso.
    Controlli: versioni proposte. Osservazione: attive da meno di
    ``observation_days`` giorni. In servizio: attive da più tempo."""
    vs = list(versions)
    since = now - timedelta(days=observation_days)

    def recent(v: Mapping[str, Any]) -> bool:
        at = v.get("activated_at")
        return at is not None and datetime.fromisoformat(str(at)) > since

    active = [v for v in vs if v.get("status") == "active"]
    return {
        "idea": sum(1 for p in proposals if p.get("state") == "proposta"),
        "trial": sum(1 for r in runs if r.get("state") in ("in_coda", "in_corso")),
        "checks": sum(1 for v in vs if v.get("status") == "proposed"),
        "observation": sum(1 for v in active if recent(v)),
        "service": sum(1 for v in active if not recent(v)),
    }


def _month(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m")


def last_months(now: datetime, n: int) -> list[str]:
    """Gli ultimi ``n`` mesi di calendario fino a quello di ``now``, dal più vecchio."""
    y, m = now.year, now.month
    out: list[str] = []
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def monthly_hits(
    outcomes: Iterable[tuple[datetime, lab_maturity.Outcome]],
    months: Sequence[str],
    cfg: lab_maturity.MaturityConfig,
) -> list[dict[str, Any]]:
    """Per mese (non cumulato): eventi verificati confrontabili, quanti avvisati
    in anticipo e, accanto, il tasso di base: la quota che il comune aveva già
    in allerta nei giorni di fondo, cioè quanti se ne prenderebbero per caso.
    Un mese senza eventi ha ``hit_rate`` e ``base_rate`` ``None``: non misurato.
    ``lift`` è ``None`` anche quando il caso è zero (rapporto infinito)."""
    by_month: dict[str, list[lab_maturity.Outcome]] = {}
    for at, o in outcomes:
        by_month.setdefault(_month(at), []).append(o)
    out: list[dict[str, Any]] = []
    for m in months:
        s = lab_maturity.score(by_month.get(m, []), cfg)
        lift = s.lift
        out.append(
            {
                "month": m,
                "events": s.events,
                "hits": s.hits,
                "hit_rate": s.hit_rate,
                "base_rate": s.base_rate,
                "lift": lift if lift is not None and math.isfinite(lift) else None,
            }
        )
    return out


def _day_end(d: date) -> datetime:
    return datetime.combine(d + timedelta(days=1), time.min, tzinfo=_ROME)


def false_alarms_monthly(
    alert_days: Iterable[tuple[str, date]],
    measured: Mapping[str, int],
    events: Iterable[tuple[str, datetime]],
    months: Sequence[str],
    *,
    now: datetime,
    window_hours: float,
    lag_hours: float,
) -> list[dict[str, Any]]:
    """Per mese: i comuni-giorno in allerta e quanti senza un evento (#1020).

    Un'allerta del comune C nel giorno D è confermata da un evento in C fra
    l'inizio di D e ``window_hours`` dopo la sua fine. Finché quella finestra,
    più ``lag_hours`` per l'arrivo dell'evento nel catalogo, non è passata è
    ``pending``, non un falso allarme. Un mese senza comuni-giorno misurati
    (``measured``, per ``YYYY-MM``) è non misurato: conti ``None``, mai zero.
    ``share`` è ``None`` senza allerte giudicate."""
    wait = timedelta(hours=window_hours + lag_hours)
    window = timedelta(hours=window_hours)
    by_comune: dict[str, list[datetime]] = {}
    for istat, at in events:
        by_comune.setdefault(istat, []).append(at)
    counts: dict[str, list[int]] = {}
    for comune, d in alert_days:
        start, end = datetime.combine(d, time.min, tzinfo=_ROME), _day_end(d)
        c = counts.setdefault(f"{d:%Y-%m}", [0, 0, 0])
        if any(start <= at <= end + window for at in by_comune.get(comune, ())):
            c[0] += 1
        elif end + wait > now:
            c[2] += 1
        else:
            c[1] += 1
    out: list[dict[str, Any]] = []
    for m in months:
        days = measured.get(m, 0)
        confirmed, false, pending = counts.get(m, [0, 0, 0])
        judged = confirmed + false
        out.append(
            {
                "month": m,
                "measured_days": days or None,
                "alerts": judged if days else None,
                "false_alarms": false if days else None,
                "pending": pending if days else None,
                "share": false / judged if days and judged else None,
            }
        )
    return out


def trials_end(
    runs: Iterable[Mapping[str, Any]],
    median_hours: Mapping[str, float],
    now: datetime,
) -> dict[str, Any]:
    """Quando finiscono le prove in coda e in corso, una dopo l'altra (#1020).

    In corso: il tempo passato diviso l'avanzamento; senza avanzamento, la
    mediana del comando meno il tempo passato. In coda: la mediana del comando.
    Un comando senza corse finite non si stima: conta in ``unestimated`` e la
    data è il minimo (``at`` è ``None`` se nessuna è stimabile)."""
    hours = 0.0
    total = estimated = 0
    for r in runs:
        state = r.get("state")
        if state not in ("in_coda", "in_corso"):
            continue
        total += 1
        median = median_hours.get(str(r.get("command")))
        started = r.get("started_at")
        if state == "in_corso" and started is not None:
            elapsed = (now - datetime.fromisoformat(str(started))).total_seconds() / 3600
            progress = _number(r.get("progress"))
            if progress is not None and 0 < progress <= 1:
                hours += max(0.0, elapsed * (1 - progress) / progress)
                estimated += 1
                continue
            if median is not None:
                hours += max(0.0, median - elapsed)
                estimated += 1
            continue
        if median is not None:
            hours += median
            estimated += 1
    return {
        "at": (now + timedelta(hours=hours)).isoformat() if estimated else None,
        "runs": total,
        "unestimated": total - estimated,
    }


__all__ = [
    "BEFORE_AFTER_KEYS",
    "KNOWN_CHECKS",
    "before_after",
    "checks",
    "confidence_level",
    "decision_summary",
    "false_alarms_monthly",
    "hazard_states",
    "last_months",
    "monthly_hits",
    "pipeline",
    "trials_end",
]
