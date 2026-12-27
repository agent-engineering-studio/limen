"""I sei controlli che si ripetono senza fine (#1048): qualità dei dati e delle previsioni.

Puro: ogni funzione prende righe già lette e dà i numeri. Misurano e propongono:
nessuno cambia una soglia, un punteggio o un'allerta. Ciò che non si è potuto
misurare è ``None`` o un conteggio a parte, mai zero.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

#: Quanti nomi mette un report: il conteggio è sempre intero.
SHOWN = 30
#: Quanto indietro si cercano i giorni misurati dell'allerta fissa.
ALERT_WINDOW_DAYS = 60


@dataclass(frozen=True, slots=True)
class DayPair:
    """Un comune in un giorno: la previsione del giorno prima e il calcolo del giorno."""

    hazard: str
    day: date
    forecast: bool | None
    observed: bool | None


def forecast_consistency(rows: Iterable[DayPair]) -> list[dict[str, Any]]:
    counts: dict[tuple[str, date], Counter[str]] = defaultdict(Counter)
    for r in rows:
        if r.forecast is None or r.observed is None:
            case = "not_measured"
        elif r.forecast and r.observed:
            case = "both"
        elif r.forecast:
            case = "only_forecast"
        elif r.observed:
            case = "only_day"
        else:
            case = "neither"
        counts[r.hazard, r.day][case] += 1
    names = ("both", "only_forecast", "only_day", "neither", "not_measured")
    return [
        {"hazard": h, "day": day.isoformat(), **{n: c[n] for n in names}}
        for (h, day), c in sorted(counts.items())
    ]


@dataclass(frozen=True, slots=True)
class Signal:
    """Una pioggia rara, un incendio o un'acqua visti da uno strumento in un comune."""

    kind: str
    hazards: tuple[str, ...]
    istat: str
    place: str
    day: date
    detail: str


def missed_events(
    signals: Iterable[Signal], events: Iterable[tuple[str, date, Sequence[str]]], *, days: int = 1
) -> list[Signal]:
    """I segnali senza un evento del registro nello stesso comune, a ``days`` giorni al più."""
    known: dict[tuple[str, str], list[date]] = defaultdict(list)
    for hazard, day, comuni in events:
        for istat in comuni:
            known[hazard, istat].append(day)
    return sorted(
        (
            s
            for s in signals
            if not any(
                abs((day - s.day).days) <= days for h in s.hazards for day in known[h, s.istat]
            )
        ),
        key=lambda s: (s.day, s.kind, s.place),
        reverse=True,
    )


@dataclass(frozen=True, slots=True)
class RainPair:
    region: str
    lead_h: int
    day: date
    forecast: float | None
    measured: float | None


def rain_bias(rows: Iterable[RainPair]) -> list[dict[str, Any]]:
    """Per regione e anticipo: le medie sugli stessi comuni-giorno, e lo scarto."""
    groups: dict[tuple[str, int], list[RainPair]] = defaultdict(list)
    for r in rows:
        groups[r.region, r.lead_h].append(r)
    out = []
    for (region, lead), mine in sorted(groups.items()):
        both = [(r.forecast, r.measured) for r in mine if None not in (r.forecast, r.measured)]
        forecast = statistics.fmean(f for f, _ in both if f is not None) if both else None
        measured = statistics.fmean(m for _, m in both if m is not None) if both else None
        out.append(
            {
                "region": region,
                "lead_h": lead,
                "comune_days": len(both),
                "not_measured": len(mine) - len(both),
                "forecast_mm": forecast,
                "measured_mm": measured,
                "difference_mm": None
                if forecast is None or measured is None
                else forecast - measured,
            }
        )
    return out


def class_reliability(
    values: Iterable[tuple[str, date, float | None, bool]],
    events: set[tuple[str, date]],
    cutoffs: Sequence[tuple[str, float]],
) -> list[dict[str, Any]]:
    """Eventi ogni mille comuni-giorno per classe prevista.

    ``values``: comune, giorno, valore previsto e se è misurato; un valore assente ma
    misurato è sotto la classe più bassa. ``cutoffs``: le classi dalla più bassa.
    """
    days: Counter[str] = Counter()
    hits: Counter[str] = Counter()
    below = f"below_{cutoffs[0][0]}"
    for istat, day, value, measured in values:
        name = "not_measured"
        if measured:
            name = next(
                (n for n, lo in reversed(cutoffs) if value is not None and value >= lo), below
            )
        days[name] += 1
        hits[name] += (istat, day) in events
    return [
        {
            "class": n,
            "comune_days": days[n],
            "events": hits[n],
            "per_thousand": None if not days[n] else 1000 * hits[n] / days[n],
        }
        for n in (below, *(n for n, _ in cutoffs), "not_measured")
    ]


def constant_alerts(
    rows: Iterable[tuple[str, date, bool | None]], with_event: set[str], *, days: int
) -> tuple[list[str], int, int]:
    """I comuni in allerta in ognuno dei loro giorni misurati, senza eventi noti; quanti
    comuni si sono giudicati e quanti no.

    Serve almeno ``days`` giorni misurati: con meno, un comune non si giudica."""
    seen: dict[str, list[bool]] = defaultdict(list)
    for istat, _, alert in rows:
        mine = seen[istat]
        if alert is not None:
            mine.append(alert)
    judged = {istat: alerts for istat, alerts in seen.items() if len(alerts) >= days}
    found = sorted(i for i, alerts in judged.items() if all(alerts) and i not in with_event)
    return found, len(judged), len(seen) - len(judged)


@dataclass(frozen=True, slots=True)
class Layer:
    id: str
    name: str
    source: str
    url: str | None
    #: La regione caricata da più tempo; ``None`` = nessuna traccia del caricamento.
    loaded: date | None


def territory_age(layers: Iterable[Layer], today: date) -> list[dict[str, Any]]:
    """L'età di ogni dato del territorio, dal più vecchio.

    ``newer_edition`` è sempre ``None``: le fonti non pubblicano un numero di edizione che
    si possa leggere da sole, e «non verificato» non è «aggiornato».
    """
    return [
        {
            "id": x.id,
            "name": x.name,
            "source": x.source,
            "url": x.url,
            "loaded": None if x.loaded is None else x.loaded.isoformat(),
            "age_days": None if x.loaded is None else (today - x.loaded) // timedelta(days=1),
            "newer_edition": None,
        }
        for x in sorted(layers, key=lambda x: (x.loaded is not None, x.loaded or today, x.id))
    ]


__all__ = [
    "ALERT_WINDOW_DAYS",
    "SHOWN",
    "DayPair",
    "Layer",
    "RainPair",
    "Signal",
    "class_reliability",
    "constant_alerts",
    "forecast_consistency",
    "missed_events",
    "rain_bias",
    "territory_age",
]
