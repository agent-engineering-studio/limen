"""Le regole del canary meteo (#862): che cosa chiede ogni consumatore e come
si conta una serie.

Un 200 non basta: un'istanza Open-Meteo che non ha un modello o una variabile
risponde 200 con la serie tutta ``null``. Misurato il 7/12/2026 (audit #852):
``/v1/archive?models=cerra`` 0/48 valori, ``era5_land`` pioggia e vento 0/48.

Pure: niente rete né impostazioni. Le usano ``limen weather-check`` e la
pagina «Meteo» (#861), che fa le stesse richieste con la stessa logica.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal

from limen.integrations.openmeteo.client import HOURLY_VARS
from limen.integrations.openmeteo.previous_runs import MODELLI as MODELLI_PIOGGIA

#: Genova, 23-24 novembre 2019: una finestra storica fissa (l'audit la usa), che
#: l'archivio ha di sicuro e che la cache dell'istanza tiene.
_GENOVA_2019 = {
    "latitude": "44.41",
    "longitude": "8.93",
    "start_date": "2019-11-23",
    "end_date": "2019-11-24",
}


@dataclass(frozen=True, slots=True)
class Probe:
    """Una richiesta come la fa un consumatore: endpoint, variabili, modelli."""

    name: str
    consumer: str
    endpoint: str
    block: str
    variables: tuple[str, ...]
    params: dict[str, str]
    models: tuple[str, ...] = ()
    required: bool = False
    #: Il consumatore scarta una serie con anche un solo ``null``
    #: (``get_rain_by_model``): per lui una serie bucata vale una vuota.
    complete: bool = False

    def series_keys(self) -> list[str]:
        """Le chiavi delle serie nella risposta.

        Con un modello solo Open-Meteo usa il nome della variabile; con più
        modelli lo suffissa con il modello (``precipitation_ecmwf_ifs025``).
        """
        if len(self.models) > 1:
            return [f"{v}_{m}" for v in self.variables for m in self.models]
        return list(self.variables)

    def query(self) -> dict[str, str]:
        out = {**self.params, self.block: ",".join(self.variables), "timezone": "UTC"}
        if self.models:
            out["models"] = ",".join(self.models)
        return out


@dataclass(frozen=True, slots=True)
class SeriesCount:
    series: str
    known: int
    total: int
    complete: bool = False

    @property
    def ok(self) -> bool:
        if self.known == 0:
            return False
        return not self.complete or self.known == self.total


@dataclass(slots=True)
class ProbeResult:
    probe: Probe
    url: str
    counts: list[SeriesCount] = field(default_factory=list)
    error: str | None = None
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.error is None and all(c.ok for c in self.counts)


def count_series(payload: object, probe: Probe) -> list[SeriesCount]:
    """Valori non nulli per ogni serie attesa. Una serie assente conta 0 su 0."""
    block = payload.get(probe.block) if isinstance(payload, dict) else None
    out: list[SeriesCount] = []
    for key in probe.series_keys():
        values = block.get(key) if isinstance(block, dict) else None
        series = values if isinstance(values, list) else []
        out.append(
            SeriesCount(
                series=key,
                known=sum(v is not None for v in series),
                total=len(series),
                complete=probe.complete,
            )
        )
    return out


def exit_code(results: list[ProbeResult]) -> int:
    """0 solo se ogni richiesta ha risposto e ogni serie ha almeno un valore."""
    return 0 if results and all(r.ok for r in results) else 1


#: Le sonde che decidono il passaggio al profilo ``autonomous`` (#862): i
#: consumatori che il profilo commuta e che l'istanza deve servire.
SWITCH_GATE: tuple[str, ...] = ("sweep", "api-30", "archive-era5", "glofas", "marine")

#: Le sonde che il passaggio non aspetta, e perché. Si stampano lo stesso:
#: non bloccano, ma non si nascondono.
NOT_GATED: dict[str, str] = {
    "rain-models": (
        "i modelli del confronto non sono sincronizzati sull'istanza (#859/#861): "
        "la scheda «Come nasce» mostra quelli che ci sono"
    ),
    "archive-cerra": "CERRA non è sul bucket (#856): limen train lo prenderà dal CDS",
}


@dataclass(frozen=True, slots=True)
class SwitchDecision:
    allowed: bool
    #: Le sonde del cancello senza dato, o non eseguite.
    failing: tuple[str, ...]


def switch_decision(results: list[ProbeResult]) -> SwitchDecision:
    """Si passa al profilo ``autonomous`` solo se ogni sonda di
    :data:`SWITCH_GATE` ha risposto con serie non vuote. Una sonda del
    cancello che manca dai risultati conta come fallita."""
    by_name = {r.probe.name: r for r in results}
    failing = tuple(n for n in SWITCH_GATE if n not in by_name or not by_name[n].ok)
    return SwitchDecision(allowed=not failing, failing=failing)


def build_probes(today: datetime, operational_model: str | None) -> list[Probe]:
    """Le richieste dei consumatori, con i loro modelli (matrice dell'audit #852)."""
    modelli = (operational_model,) if operational_model else ()
    fine_api = (today - timedelta(days=1)).date()
    return [
        Probe(
            name="sweep",
            consumer="sweep orario e previsioni: pioggia, suolo, neve, meteo FWI",
            endpoint="forecast",
            block="hourly",
            variables=tuple(HOURLY_VARS),
            params={
                "latitude": "41.1",
                "longitude": "16.8",
                "past_days": "1",
                "forecast_days": "2",
            },
            models=modelli,
            required=True,
        ),
        Probe(
            name="rain-models",
            consumer="scheda cella «Come nasce»: pioggia 72 h modello per modello",
            endpoint="forecast",
            block="hourly",
            variables=("precipitation",),
            params={"latitude": "41.1", "longitude": "16.8", "forecast_hours": "72"},
            models=MODELLI_PIOGGIA,
            complete=True,
        ),
        Probe(
            name="api-30",
            consumer="pioggia antecedente API_30 (frana)",
            endpoint="archive",
            block="daily",
            variables=("precipitation_sum",),
            params={
                "latitude": "41.1",
                "longitude": "16.8",
                "start_date": (fine_api - timedelta(days=29)).isoformat(),
                "end_date": fine_api.isoformat(),
            },
            models=modelli,
        ),
        Probe(
            name="archive-era5",
            consumer="backtest, climatologie, fwi-backfill (laboratorio, era5)",
            endpoint="archive",
            block="hourly",
            variables=(
                "precipitation",
                "temperature_2m",
                "relative_humidity_2m",
                "wind_speed_10m",
                "soil_moisture_0_to_7cm",
            ),
            params=_GENOVA_2019,
            models=("era5",),
        ),
        Probe(
            name="archive-cerra",
            consumer="limen train: feature di pioggia (cerra)",
            endpoint="archive",
            block="hourly",
            variables=("precipitation",),
            params=_GENOVA_2019,
            models=("cerra",),
        ),
        Probe(
            name="glofas",
            consumer="portata GloFAS: H della frana, ramo fluviale dell'alluvione",
            endpoint="flood",
            block="daily",
            variables=("river_discharge",),
            # Il Po a Pontelagoscuro: un fiume che GloFAS ha di sicuro.
            params={
                "latitude": "44.89",
                "longitude": "11.61",
                "past_days": "31",
                "forecast_days": "7",
            },
        ),
        Probe(
            name="marine",
            consumer="onde: segnale costiero di H (frana)",
            endpoint="marine",
            block="hourly",
            variables=("wave_height",),
            params={"latitude": "41.25", "longitude": "16.95", "forecast_days": "3"},
        ),
    ]


#: Lo stato di un modello della catena dello sweep (#859), come lo legge
#: ``weather-check``: gli stessi motivi di salto dello sweep, più ``error``
#: per una richiesta che non ha risposto.
ChainState = Literal["ok", "stalled_run", "empty", "stale_data", "error"]

#: Il nome del primario quando non lo si nomina: l'API pubblica sceglie da sé.
BEST_MATCH = "best_match"


@dataclass(frozen=True, slots=True)
class ChainLink:
    """Un modello della catena dello sweep e il suo stato, adesso."""

    model: str
    state: ChainState
    #: L'ultima ora con un valore di pioggia, se la risposta ne ha una.
    data_until: datetime | None = None
    #: Il tipo d'errore di una richiesta fallita (``HTTP 503``, ``ConnectError``).
    error: str | None = None


def chain_probe(model: str | None) -> Probe:
    """La pioggia che lo sweep chiede a un modello della catena.

    ``model`` ``None`` è il primario non nominato: la stessa richiesta dello
    sweep senza ``OPENMETEO__MODELS``.
    """
    return Probe(
        name=f"chain:{model or BEST_MATCH}",
        consumer="catena dei modelli dello sweep (#859)",
        endpoint="forecast",
        block="hourly",
        variables=("precipitation",),
        params={
            "latitude": "41.1",
            "longitude": "16.8",
            "past_days": "1",
            "forecast_days": "2",
            "timeformat": "unixtime",
        },
        models=(model,) if model else (),
        required=True,
    )


def chain_state(payload: object, now: datetime) -> tuple[ChainState, datetime | None]:
    """Lo stato di un modello dalla sua risposta, con la regola dello sweep.

    ``empty``: nessuna ora con un valore; ``stale_data``: l'ultima ora con un
    valore viene prima dell'ora di adesso (``window_problem`` dello sweep).
    """
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    times = hourly.get("time") if isinstance(hourly, dict) else None
    values = hourly.get("precipitation") if isinstance(hourly, dict) else None
    last: datetime | None = None
    if isinstance(times, list) and isinstance(values, list):
        for t, v in zip(times, values, strict=False):
            if v is not None and isinstance(t, int | float):
                ts = datetime.fromtimestamp(t, UTC)
                if last is None or ts > last:
                    last = ts
    if last is None:
        return "empty", None
    if last < now.replace(minute=0, second=0, microsecond=0):
        return "stale_data", last
    return "ok", last


def chain_choice(links: Iterable[ChainLink]) -> str | None:
    """Il modello che lo sweep userebbe: il primo ``ok`` della catena.

    ``None`` è catena esaurita: nessuna pioggia, «non misurato».
    """
    return next((link.model for link in links if link.state == "ok"), None)


def render_chain(links: Sequence[ChainLink]) -> list[str]:
    """La catena per ``weather-check``: ogni modello in ordine, lo stato, la scelta."""
    if not links:
        return []
    righe = ["catena dei modelli dello sweep (OPENMETEO__MODELS, poi i ripieghi):"]
    largo = max(len(link.model) for link in links)
    for i, link in enumerate(links, start=1):
        ruolo = "primario" if i == 1 else "ripiego "
        riga = f"  {i}. {link.model:<{largo}}  {ruolo}  {link.state}"
        if link.data_until is not None:
            riga += f"  (dati fino a {link.data_until:%Y-%m-%d %H:%M} UTC)"
        if link.error is not None:
            riga += f"  — {link.error}"
        righe.append(riga)
    scelto = chain_choice(links)
    if scelto is None:
        righe.append("  → nessun modello risponde: catena esaurita, lo sweep non misura la pioggia")
    elif scelto == links[0].model:
        righe.append(f"  → lo sweep userebbe {scelto} (il primario)")
    else:
        righe.append(f"  → lo sweep userebbe {scelto}: ripiego, il primario è saltato")
    return righe
