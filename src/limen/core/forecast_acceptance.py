"""Il collaudo delle previsioni di un pericolo (#1048): dati veri, metodo corretto, risultati.

Il protocollo è ``docs/collaudo-previsioni.md``, i numeri sono quelli di ``benchmark.yaml``.
Puro: niente database e niente rete. Un punto che non si è potuto verificare è
``inconclusive``, mai superato.
"""

from __future__ import annotations

import random
import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from limen.core import benchmark as bm
from limen.core.lab_evidence import Criterion, Outcome, combine
from limen.core.models.hazard import HazardType

#: Gli orizzonti che fanno «entro 72 ore».
HORIZONS = (24, 48, 72)
#: Il numero di eventi da rileggere: tutti fino a qui, poi un campione.
REVIEWED = 30
SCORE_TOLERANCE = 0.001

type DayState = Literal["alert", "calm", "late", "not_measured"]


def comune_day(
    alerts: Sequence[bool | None], computed: Sequence[datetime | None], day_start: datetime
) -> DayState:
    """Lo stato di un comune in un giorno, dalle tre previsioni che lo riguardano.

    Se ne manca una il giorno non è misurato: contarlo solo quando le altre
    avvisano gonfierebbe i colti. ``late``: una previsione è stata scritta a
    giorno iniziato e nessuna in tempo avvisava.
    """
    if None in alerts or None in computed or len(alerts) != len(HORIZONS):
        return "not_measured"
    on_time = [c is not None and c < day_start for c in computed]
    if any(a and ok for a, ok in zip(alerts, on_time, strict=True)):
        return "alert"
    return "calm" if all(on_time) else "late"


@dataclass(frozen=True, slots=True)
class AcceptanceEvent:
    slug: str
    day: date
    season: str
    episode: str
    comuni: tuple[str, ...]
    #: Testate o enti diversi che lo riportano.
    outlets: int
    #: Il periodo del catalogo: ``calibrazione`` vuol dire usato per tarare.
    period: str
    #: L'esito della rilettura delle fonti; ``None`` = non riletto dopo l'ultima modifica.
    reviewed_ok: bool | None = None


@dataclass(frozen=True, slots=True)
class AcceptanceInputs:
    hazard: HazardType
    events: tuple[AcceptanceEvent, ...]
    #: Per i comuni degli eventi, lo stato di ogni giorno.
    days: Mapping[str, Mapping[date, DayState]]
    #: I comuni-giorno di tutta Italia per stato.
    totals: Mapping[str, int]
    season_of: Mapping[date, str]
    #: Gli scarti fra punteggio salvato e ricalcolato; ``None`` = non riletti.
    residuals: Sequence[float] | None
    #: Il secondo conteggio, scritto in SQL; ``None`` = non riuscito.
    second_count: Mapping[str, int] | None
    protocol: bm.Protocollo = field(default_factory=bm.protocollo)


@dataclass(frozen=True, slots=True)
class AcceptanceResult:
    outcome: Outcome
    reasons: tuple[str, ...]
    criteria: tuple[Criterion, ...]
    counts: Mapping[str, int]
    hit_rate: bm.Intervallo
    #: Quota dei comuni-giorno in allerta in tutta Italia.
    base_rate: float | None
    #: Colti con le date mescolate: media e limite alto.
    shuffled: tuple[float, float] | None
    to_review: tuple[str, ...]


def events_to_review(events: Iterable[AcceptanceEvent], seed: int) -> list[str]:
    slugs = sorted(e.slug for e in events)
    if len(slugs) <= REVIEWED:
        return slugs
    return sorted(random.Random(seed).sample(slugs, REVIEWED))


def event_state(e: AcceptanceEvent, i: AcceptanceInputs, day: date | None = None) -> DayState:
    states = [i.days.get(c, {}).get(day or e.day, "not_measured") for c in e.comuni]
    if not states or "not_measured" in states:
        return "not_measured"
    if "alert" in states:
        return "alert"
    return "late" if "late" in states else "calm"


def count(i: AcceptanceInputs) -> dict[str, int]:
    """Gli stessi numeri che il secondo conteggio rifà in SQL."""
    states = Counter(event_state(e, i) for e in i.events)
    return {
        "events": len(i.events),
        "events_caught": states["alert"],
        "events_late": states["late"],
        "events_not_measured": states["not_measured"],
        "comune_days_alert": i.totals.get("alert", 0),
        "comune_days_calm": i.totals.get("calm", 0),
        "comune_days_late": i.totals.get("late", 0),
        "comune_days_not_measured": i.totals.get("not_measured", 0),
    }


def shuffled_rates(events: Sequence[AcceptanceEvent], i: AcceptanceInputs) -> list[float] | None:
    """I colti con ogni evento spostato in un giorno a caso della stessa stagione.

    I comuni restano i loro: una previsione che avvisa sempre negli stessi posti
    coglie anche le date a caso, e qui si vede.
    """
    pools = [
        [
            state == "alert"
            for day, season in i.season_of.items()
            if season == e.season and (state := event_state(e, i, day)) in ("alert", "calm")
        ]
        for e in events
    ]
    if not pools or not all(pools):
        return None
    rng = random.Random(i.protocol.seme)
    return [statistics.fmean(rng.choice(p) for p in pools) for _ in range(i.protocol.repliche)]


def _check(name: str, ok: bool | None, reason: str) -> Criterion:
    outcome: Outcome = "inconclusive" if ok is None else "GO" if ok else "NO-GO"
    return Criterion(name, outcome, reason)


def _sources(i: AcceptanceInputs, chosen: Sequence[str]) -> Criterion:
    single = [e.slug for e in i.events if e.outlets < 2]
    by_slug = {e.slug: e for e in i.events}
    # Anche fuori dal campione, che cambia a ogni evento nuovo.
    wrong = [e.slug for e in i.events if e.reviewed_ok is False]
    missing = [s for s in chosen if by_slug[s].reviewed_ok is None]
    if single or wrong:
        return _check(
            "sources",
            False,
            f"{len(single)} eventi con meno di due fonti, {len(wrong)} sbagliati alla rilettura",
        )
    return _check(
        "sources",
        None if missing or not chosen else True,
        f"{len(missing)} eventi da rileggere su {len(chosen)}",
    )


def evaluate(i: AcceptanceInputs) -> AcceptanceResult:
    p = i.protocol
    counts = count(i)
    judged = [e for e in i.events if event_state(e, i) != "not_measured"]
    episodes = len({e.episode for e in judged})
    enough = len(judged) >= p.min_events and episodes >= p.min_episodes
    hit = bm.recall_a_cluster(
        [
            bm.EsitoEvento(
                bm.EventoVero(e.slug, e.day, e.episode, "", e.season),
                "colto" if event_state(e, i) == "alert" else "mancato",
            )
            for e in judged
        ],
        p,
    )
    in_time = counts["comune_days_alert"] + counts["comune_days_calm"]
    base = counts["comune_days_alert"] / in_time if in_time else None
    rates = shuffled_rates(judged, i)
    shuffled = None
    if rates is not None:
        ordered = sorted(rates)
        top = ordered[min(len(ordered) - 1, int(len(ordered) * (1 + p.livello) / 2))]
        shuffled = (statistics.fmean(rates), top)
    late_only = in_time == 0 and counts["comune_days_late"] > 0
    tuned = sum(e.period == "calibrazione" for e in judged)
    worst = None if not i.residuals else max(i.residuals)
    different = [k for k in counts if counts[k] != (i.second_count or {}).get(k)]
    chosen = events_to_review(i.events, p.seme)
    # I non misurati contati come mancati: il peggio che potrebbe essere successo.
    worst_case = counts["events_caught"] / counts["events"] if counts["events"] else None
    covered = worst_case is not None and worst_case >= p.obiettivo
    sample = _check(
        "sample",
        True if enough else None,
        f"{len(judged)} eventi misurati in {episodes} episodi, "
        f"ne servono {p.min_events} in {p.min_episodes}",
    )
    criteria = (
        _sources(i, chosen),
        _check(
            "scores_recomputed",
            None if worst is None else worst <= SCORE_TOLERANCE,
            "nessun punteggio riletto" if worst is None else f"scarto massimo {worst:.4f}",
        ),
        _check(
            "forecast_before_event",
            False if late_only else True if in_time else None,
            f"{counts['comune_days_late']} comuni-giorno con una previsione scritta a giorno "
            f"iniziato, {counts['events_late']} eventi",
        ),
        _check(
            "events_not_used_to_tune",
            None if not judged else tuned == 0,
            f"{tuned} eventi del periodo di taratura",
        ),
        _check(
            "base_rate",
            None if base is None else True,
            "nessun comune-giorno misurato" if base is None else f"{base:.1%} dei comuni-giorno",
        ),
        _check(
            "second_count",
            None if i.second_count is None else not different,
            "secondo conteggio non riuscito"
            if i.second_count is None
            else f"{len(different)} numeri diversi su {len(counts)}"
            + (f": {', '.join(different)}" if different else ""),
        ),
        _check(
            "better_than_chance",
            None
            if not enough or shuffled is None or hit.stima is None
            else hit.stima > shuffled[1],
            "non misurabile"
            if shuffled is None
            else f"con le date mescolate se ne colgono {shuffled[0]:.1%}, fino a {shuffled[1]:.1%}",
        ),
        sample,
        _check(
            "coverage",
            True if covered or not counts["events_not_measured"] else None,
            f"{counts['events_not_measured']} eventi non misurati"
            + ("" if worst_case is None else f": contati come mancati, {worst_case:.1%} colti"),
        ),
        _check(
            "hit_rate",
            None if not enough or hit.stima is None else hit.stima >= p.obiettivo,
            "non misurabile"
            if hit.stima is None
            else f"{hit.stima:.1%} colti, obiettivo {p.obiettivo:.0%}",
        ),
        _check(
            "alert_load",
            None if not enough or base is None else base <= p.carico_massimo,
            "non misurabile"
            if base is None
            else f"{base:.1%} dei comuni-giorno in allerta, al più {p.carico_massimo:.0%}",
        ),
    )
    outcome, reasons = combine(criteria)
    if not enough:
        # Sotto il minimo il verdetto non si dà, nemmeno negativo (FR-015).
        outcome = "inconclusive"
    return AcceptanceResult(
        outcome, tuple(reasons), criteria, counts, hit, base, shuffled, tuple(chosen)
    )


def metrics(i: AcceptanceInputs, r: AcceptanceResult) -> dict[str, Any]:
    return {
        "outcome": r.outcome,
        "hazard": i.hazard.value,
        "counts": dict(r.counts),
        "hit_rate": bm.intervallo(r.hit_rate),
        "base_rate": r.base_rate,
        "shuffled_mean": None if r.shuffled is None else r.shuffled[0],
        "shuffled_high": None if r.shuffled is None else r.shuffled[1],
        "events_to_review": len(r.to_review),
        "criteria": [
            {"name": c.name, "outcome": c.outcome, "reason": c.reason} for c in r.criteria
        ],
    }


__all__ = [
    "HORIZONS",
    "REVIEWED",
    "SCORE_TOLERANCE",
    "AcceptanceEvent",
    "AcceptanceInputs",
    "AcceptanceResult",
    "DayState",
    "comune_day",
    "count",
    "evaluate",
    "event_state",
    "events_to_review",
    "metrics",
    "shuffled_rates",
]
