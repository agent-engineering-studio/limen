"""``limen weather-check`` — il meteo che i consumatori chiedono risponde davvero? (#862)

Un 200 non basta: un'istanza Open-Meteo che non ha un modello o una variabile
risponde 200 con la serie tutta ``null``. Misurato il 7/12/2026 (audit #852):
``/v1/archive?models=cerra`` 0/48 valori, ``era5_land`` pioggia e vento 0/48,
mentre il vecchio ``meteo-check`` — solo ``/v1/forecast``, senza ``models`` —
passava. Questo canary chiede, per ogni consumatore, **le sue variabili con i
suoi modelli**, sugli URL configurati (previsione, archivio, portate, onde), e
conta i valori non nulli di ogni serie.

Esce con 1 se una serie è vuota (o bucata, per chi scarta le serie con un
``null``) o una richiesta fallisce: è un cancello, non
solo una diagnosi. Ogni riga dice se il dato è indispensabile al punteggio o
facoltativo, ma anche una serie facoltativa vuota fa fallire il controllo: è
un consumatore che riceve zero valori senza errore.

Non tocca il database né l'object store. ``--base-url`` punta tutte le sonde
alla stessa istanza (``make meteo-check`` la usa dall'host, dove i nomi di
rete dei container non risolvono); senza, valgono gli URL che il codice usa.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from tenacity import RetryError

from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.openmeteo.client import (
    HOURLY_VARS,
    archive_url,
    forecast_url,
    weather_model,
)
from limen.integrations.openmeteo.flood import flood_url, marine_url
from limen.integrations.openmeteo.previous_runs import MODELLI as MODELLI_PIOGGIA

#: Una sonda fallisce in fretta: un 429 o un 5xx isolato si riprova una volta.
_TENTATIVI = 2

_ENDPOINT_PATH = {
    "forecast": "/v1/forecast",
    "archive": "/v1/archive",
    "flood": "/v1/flood",
    "marine": "/v1/marine",
}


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


def build_probes(today: datetime) -> list[Probe]:
    """Le richieste dei consumatori, con i loro modelli (matrice dell'audit #852)."""
    operativo = weather_model()
    modelli = (operativo,) if operativo else ()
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


def resolve_urls(base_url: str | None) -> dict[str, str]:
    """Gli URL da sondare: tutti sull'istanza ``base_url``, o quelli del codice."""
    if base_url:
        base = base_url.rstrip("/")
        return {k: f"{base}{path}" for k, path in _ENDPOINT_PATH.items()}
    return {
        "forecast": forecast_url(),
        "archive": archive_url(),
        "flood": flood_url(),
        "marine": marine_url(),
    }


async def run_probe(probe: Probe, url: str, client: httpx.AsyncClient) -> ProbeResult:
    result = ProbeResult(probe=probe, url=url)
    started = time.monotonic()
    try:
        resp = await fetch_with_retry(
            "GET", url, client=client, params=probe.query(), max_attempts=_TENTATIVI
        )
        # Un 4xx torna come risposta, non come eccezione (``_http``).
        if resp.status_code >= 400:
            result.error = f"HTTP {resp.status_code}: {resp.text[:200]}"
        else:
            result.counts = count_series(resp.json(), probe)
    except httpx.HTTPStatusError as exc:
        result.error = f"HTTP {exc.response.status_code}: {exc.response.text[:200]}"
    except (httpx.HTTPError, RetryError, TimeoutError, OSError, ValueError) as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    result.seconds = time.monotonic() - started
    return result


def render(result: ProbeResult) -> list[str]:
    probe = result.probe
    stato = "ok  " if result.ok else "FAIL"
    peso = "indispensabile" if probe.required else "facoltativo"
    modelli = ",".join(probe.models) or "(nessuno)"
    righe = [
        f"{stato}  {probe.name:<14} {peso:<14} {result.seconds:5.2f}s  {probe.consumer}",
        f"      {result.url}  models={modelli}",
    ]
    if result.error is not None:
        righe.append(f"      richiesta fallita — {result.error}")
        return righe
    largo = max((len(c.series) for c in result.counts), default=0)
    for c in result.counts:
        if c.ok:
            esito = f"{c.known}/{c.total}"
        elif c.known == 0:
            esito = f"VUOTA ({c.known}/{c.total}) — l'istanza non ha questa serie"
        else:
            esito = f"INCOMPLETA ({c.known}/{c.total}) — il consumatore la scarta"
        righe.append(f"      {c.series:<{largo}}  {esito}")
    return righe


async def run(base_url: str | None = None) -> int:
    urls = resolve_urls(base_url)
    client = await SharedHttpClient.get()
    results: list[ProbeResult] = []
    try:
        for probe in build_probes(datetime.now(UTC)):
            result = await run_probe(probe, urls[probe.endpoint], client)
            results.append(result)
            print("\n".join(render(result)))
    finally:
        await SharedHttpClient.aclose()
    vuote = sum(1 for r in results if not r.ok)
    print()
    if vuote:
        print(f"{vuote}/{len(results)} consumatori senza dato: serie vuote o richieste fallite.")
        return exit_code(results)
    print(f"tutti i {len(results)} consumatori ricevono dati non nulli.")
    return exit_code(results)
