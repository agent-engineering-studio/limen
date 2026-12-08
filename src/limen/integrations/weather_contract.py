"""Il contratto di un fornitore meteo (#854, parte di #850).

:class:`limen.integrations.weather.WeatherSource` dice **che cosa** si chiede;
questo modulo dice **come** deve arrivare la risposta, perché due fornitori
che rispettano la stessa firma possono ancora dare numeri diversi per la
stessa ora: kelvin invece di gradi, m/s invece di km/h, l'ora etichettata
all'inizio invece che alla fine, uno zero dove il dato manca.

Le regole, versionate da :data:`CONTRACT_VERSION`:

1. **Unità** (:data:`UNITS`): pioggia in mm nell'ora, temperatura a 2 m in °C,
   umidità relativa in %, vento a 10 m in km/h. La conversione la fa
   l'adattatore, mai il consumatore.
2. **Tempo** (:data:`TIME_CONVENTION`): ogni campione è etichettato con la
   **fine** dell'ora che descrive, in UTC, con fuso esplicito e allo scoccare
   dell'ora. La pioggia delle 13:00 è quella caduta fra le 12:00 e le 13:00,
   come la «preceding hour sum» di Open-Meteo.
3. **Mancante = ``None``, mai ``0``**: un'ora o un giorno che la fonte non ha
   resta ``None``; una pioggia antecedente senza nessun giorno noto è
   ``None``. Uno zero vale «asciutto», cioè la lettura rassicurante
   (CLAUDE.md, «non misurato ≠ nessun pericolo»).
4. **Provenienza**: ogni lettura ha un :class:`WeatherProvenance` con
   fornitore e modello non vuoti e l'endpoint chiesto.
5. **Degrado**: una lettura che non raggiunge la fonte restituisce il neutro
   (``None`` per il punto e per la pioggia antecedente, una serie vuota per
   ogni nodo della griglia, nello stesso numero dei nodi) e logga
   ``integration.degraded``. Non solleva mai.

Il kit di conformità sta in ``tests/unit/weather_contract.py``: ogni
fornitore nuovo lo passa prima di entrare. Qui stanno solo i controlli puri
su un campione e su una provenienza, che il kit usa. Nessun fornitore nuovo
(ADR 0001, ``docs/misure/earthkit-poc-853.md``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Protocol

from limen.integrations.weather import WeatherProvenance, WeatherSource

if TYPE_CHECKING:
    from limen.integrations.openmeteo.dtos import WeatherSample

CONTRACT_VERSION: Final = "1.0"

#: Campo di :class:`WeatherSample` → unità del contratto.
UNITS: Final[dict[str, str]] = {
    "precipitation_mm": "mm/h",
    "temperature_c": "°C",
    "relative_humidity_pct": "%",
    "wind_speed_kmh": "km/h",
}

TIME_CONVENTION: Final = "hour-ending UTC"

#: Intervalli fisici entro cui un valore nell'unità giusta deve stare. Non
#: sono soglie di punteggio: servono a vedere un kelvin (283) o una frazione
#: (0,8 invece di 80 %) passati per buoni.
PLAUSIBLE: Final[dict[str, tuple[float, float]]] = {
    "precipitation_mm": (0.0, 500.0),
    "temperature_c": (-60.0, 60.0),
    "relative_humidity_pct": (0.0, 100.0),
    "wind_speed_kmh": (0.0, 400.0),
}


class WeatherProvider(WeatherSource, Protocol):
    """Un :class:`WeatherSource` che rispetta il contratto di questo modulo.

    Stessa firma: il contratto non aggiunge metodi, vincola i valori. Lo si
    dichiara passando il kit ``tests/unit/weather_contract.py``.
    """


@dataclass(frozen=True, slots=True)
class ContractViolation:
    """Una regola non rispettata. ``code`` è stabile, ``detail`` è per chi legge."""

    code: str
    detail: str


def check_sample(sample: WeatherSample, *, where: str) -> list[ContractViolation]:
    """Tempo e intervalli fisici di un campione; il confronto coi valori lo fa il kit."""
    out: list[ContractViolation] = []
    ts = sample.timestamp
    if ts.tzinfo is None or ts.utcoffset() != timedelta(0):
        out.append(ContractViolation("timezone", f"{where}: {ts.isoformat()} non è in UTC"))
    if (ts.minute, ts.second, ts.microsecond) != (0, 0, 0):
        out.append(
            ContractViolation("time_convention", f"{where}: {ts.isoformat()} non è un'ora piena")
        )
    for name, (low, high) in PLAUSIBLE.items():
        value = getattr(sample, name)
        if value is None:
            continue
        if not math.isfinite(value) or not low <= value <= high:
            out.append(
                ContractViolation(
                    "units", f"{where}: {name}={value} fuori da [{low}, {high}] {UNITS[name]}"
                )
            )
    return out


def check_provenance(provenance: object, *, endpoint: str) -> list[ContractViolation]:
    """La provenienza c'è, dice chi e quale modello, ed echeggia l'endpoint."""
    if not isinstance(provenance, WeatherProvenance):
        return [
            ContractViolation(
                "provenance", f"{type(provenance).__name__} non è un WeatherProvenance"
            )
        ]
    out: list[ContractViolation] = []
    if not provenance.provider.strip():
        out.append(ContractViolation("provenance", "fornitore vuoto"))
    if not provenance.model.strip():
        out.append(ContractViolation("provenance", "modello vuoto"))
    if provenance.endpoint != endpoint:
        out.append(
            ContractViolation(
                "provenance", f"endpoint {provenance.endpoint!r} invece di {endpoint!r}"
            )
        )
    return out


__all__ = [
    "CONTRACT_VERSION",
    "PLAUSIBLE",
    "TIME_CONVENTION",
    "UNITS",
    "ContractViolation",
    "WeatherProvider",
    "check_provenance",
    "check_sample",
]
