"""Il reforecast GloFAS v5 (#1044): quale corsa chiedere, come, e quando la prova vale.

Puro: niente rete e niente disco. Una corsa di riferimento (``year/month/day``)
rifà, con il modello di oggi, le previsioni dello stesso giorno degli anni passati
(``hyear/hmonth/hday``): sono due date diverse e si registrano tutte e due. Solo
una corsa dal primo ciclo operativo in poi prova v5; prima sono pre-rilascio.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from glofas_ewds.request import FORECAST_DAYS

# https://confluence.ecmwf.int/spaces/CEMS/pages/242067364/Model%2BOutput
FIRST_CYCLE = date(2026, 12, 13)
VERSION = "version_5_0"
PRODUCT = "control_reforecast"
VARIABLE = "average_river_discharge_in_the_last_24_hours"
#: Le chiavi che cambiano da una corsa all'altra: il resto è la configurazione.
_DATES = ("year", "month", "day", "hyear", "hmonth", "hday")


@dataclass(frozen=True, slots=True)
class Offer:
    """Una corsa di riferimento e la data storica che il catalogo offre per lei."""

    cycle: date
    hindcast: date


def months_to_search(today: date) -> list[tuple[int, int]]:
    """I mesi dal primo ciclo operativo a oggi, dal più recente."""
    out = []
    year, month = today.year, today.month
    while (year, month) >= (FIRST_CYCLE.year, FIRST_CYCLE.month):
        out.append((year, month))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return out


def latest_cycle(year: int, month: int, constraints: Mapping[str, Any], today: date) -> date | None:
    """L'ultima corsa operativa offerta in quel mese; ``None`` se il mese non ne ha.

    Con una combinazione che non esiste l'EWDS risponde lo stesso, con i valori
    possibili delle altre date: la versione vuota dice che la risposta non vale.
    """
    if VERSION not in (constraints.get("system_version") or []):
        return None
    days = [date(year, month, int(d)) for d in constraints.get("day") or []]
    return max((d for d in days if FIRST_CYCLE <= d <= today), default=None)


def offer(cycle: date, constraints: Mapping[str, Any]) -> Offer | None:
    """La data storica più recente di ``cycle``, se il prodotto si può chiedere in NetCDF."""
    wanted = {
        "system_version": VERSION,
        "product_type": PRODUCT,
        "variable": VARIABLE,
        "timespan": "time_mean",
        "data_format": "netcdf",
        "download_format": "unarchived",
    }
    if any(v not in (constraints.get(k) or []) for k, v in wanted.items()):
        return None
    years, months, days = (constraints.get(k) or [] for k in ("hyear", "hmonth", "hday"))
    if not years or len(months) != 1 or len(days) != 1:
        return None
    return Offer(cycle, date(max(int(y) for y in years), int(months[0]), int(days[0])))


def leads_hours() -> tuple[float, ...]:
    return tuple(24.0 * d for d in range(1, FORECAST_DAYS + 1))


def request(o: Offer, area: Any) -> dict[str, Any]:
    c, h = o.cycle, o.hindcast
    return {
        "system_version": [VERSION],
        "product_type": [PRODUCT],
        "timespan": ["time_mean"],
        "variable": [VARIABLE],
        "year": [str(c.year)],
        "month": [f"{c.month:02d}"],
        "day": [f"{c.day:02d}"],
        "hyear": [str(h.year)],
        "hmonth": [f"{h.month:02d}"],
        "hday": [f"{h.day:02d}"],
        "leadtime_hour": [str(int(x)) for x in leads_hours()],
        "data_format": "netcdf",
        "download_format": "unarchived",
        "area": list(area),
    }


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(
    req: Mapping[str, Any], library: str, markers: Mapping[str, str], node: tuple[float, float]
) -> str:
    """La configurazione della prova: richiesta senza date, libreria, segni di versione, nodo."""
    fixed = {k: v for k, v in req.items() if k not in _DATES}
    return digest(
        {"request": fixed, "library": library, "markers": dict(markers), "node": list(node)}
    )


def proof_problem(
    proof: Mapping[str, Any] | None, expected: str, now: datetime, max_age_days: int
) -> str | None:
    """Perché la prova del canary non basta a scaricare; ``None`` se basta."""
    if not proof:
        return "manca una prova del reforecast v5"
    try:
        outcome, config = proof["outcome"], proof["fingerprint"]
        cycle = date.fromisoformat(proof["reference_cycle"])
        verified = datetime.fromisoformat(proof["verified_at"])
        age = now - verified
    except (KeyError, TypeError, ValueError):
        return "la prova del reforecast v5 non si legge"
    if outcome != "GO":
        return f"l'ultima prova del reforecast v5 è {outcome}"
    if cycle < FIRST_CYCLE:
        return "la prova riguarda una corsa pre-rilascio"
    if config != expected:
        return "la prova riguarda un'altra configurazione della richiesta"
    if age < timedelta(0) or age > timedelta(days=max_age_days):
        return f"la prova ha più di {max_age_days} giorni"
    return None
