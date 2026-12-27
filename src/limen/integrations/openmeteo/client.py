"""Open-Meteo HTTP client (forecast + ERA5 historical).

We deliberately call the REST API directly via ``httpx`` rather than
through the ``openmeteo-requests`` SDK: the JSON shape is simple, the
SDK pulls in extra runtime dependencies, and we want full control over
retries/timeouts (see :mod:`limen.integrations._http`).

Spatial sampling: Open-Meteo grids are at ~9 km resolution. To minimise
calls, every AOI request is sampled at the **AOI bbox centroid**; the
caller (Phase 3 scoring engine) is responsible for clustering risk
cells by their nearest meteo centroid before invoking us.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

import httpx
from tenacity import RetryError

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.openmeteo.dtos import MeteoSnapshot, ModelRain, WeatherSample
from limen.integrations.openmeteo.profile import (
    INSTANCE_PATHS,
    PUBLIC_URLS,
    endpoint_url,
    is_public_url,
    operational_model,
)
from limen.observability.metrics import get_metrics

if TYPE_CHECKING:
    pass

log = get_logger(__name__)

#: Gli endpoint pubblici. Restano i default: un deployment che non ospita
#: nulla non deve configurare niente. ``OPENMETEO__PROFILE`` (#862) o gli
#: ``OPENMETEO__*_URL`` li sostituiscono con l'istanza propria (#142).
FORECAST_URL = PUBLIC_URLS["forecast"]
ARCHIVE_URL = PUBLIC_URLS["archive"]
PREVIOUS_RUNS_URL = PUBLIC_URLS["previous_runs"]
HISTORICAL_FORECAST_URL = PUBLIC_URLS["historical_forecast"]


def forecast_url() -> str:
    return endpoint_url("forecast")


def archive_url() -> str:
    return endpoint_url("archive")


def previous_runs_url() -> str:
    return endpoint_url("previous_runs")


def historical_forecast_url() -> str:
    return endpoint_url("historical_forecast")


#: Nel ``.env`` varrebbe anche per i container, dove ``127.0.0.1`` è un altro.
RIMEDIO_INDIRIZZO = (
    "accendere il servizio meteo; dal computer, solo davanti al comando e non nel .env: "
    "OPENMETEO__PROFILE=autonomous OPENMETEO__INSTANCE_URL=http://127.0.0.1:8085"
)


async def istanza_senza_indirizzo() -> str | None:
    """Il nome dell'istanza propria, se da qui non si risolve; ``None`` se va bene.

    ``http://openmeteo:8080`` esiste solo sulla rete dello stack. Un comando
    lanciato dal computer calcolerebbe tutto «non misurato» sopra la previsione
    buona del worker (#1066). Solo per i comandi a mano, mai nei job: per Docker
    anche un container fermo è senza indirizzo, e lì il worker deve scrivere
    «non misurato».
    """
    urls = [endpoint_url(e) for e in INSTANCE_PATHS]
    for nome in sorted({httpx.URL(u).host for u in urls if not is_public_url(u)}):
        try:
            await asyncio.get_running_loop().getaddrinfo(nome, None)
        except OSError:
            return nome
    return None


async def timed_get(
    url: str, *, client: httpx.AsyncClient, params: dict[str, Any], call: str
) -> httpx.Response:
    """Una GET a Open-Meteo che registra la sua durata in ``openmeteo.api.duration``.

    Misura anche le chiamate fallite (``outcome=error``, compreso un 4xx, che
    ``fetch_with_retry`` restituisce invece di sollevare): una fonte lenta che
    poi degrada è proprio quella da vedere in Grafana.
    """
    started = time.monotonic()
    outcome = "error"
    try:
        resp = await fetch_with_retry("GET", url, client=client, params=params)
        outcome = "ok" if resp.status_code < 400 else "error"
        return resp
    finally:
        get_metrics().openmeteo_api_duration.record(
            time.monotonic() - started, {"call": call, "outcome": outcome}
        )


def weather_model() -> str | None:
    """Il modello da nominare, quando ce n'e' uno.

    L'API pubblica sceglie da se' con `best_match`; un'istanza propria serve
    solo cio' che ha sincronizzato e va nominata, o risponde a vuoto.
    """
    return operational_model(get_settings().openmeteo)


# Per project doc §2.3 — the dynamic-weather variables we need.
HOURLY_VARS = [
    "precipitation",
    "soil_moisture_0_to_7cm",
    "soil_moisture_7_to_28cm",
    "snowfall",
    "snow_depth",
    # Fire weather (#61). Same request, three more columns: the FWI chain
    # needs temperature, humidity and wind at local noon, and Open-Meteo
    # charges per call, not per variable.
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
]

# Exceptions classified as "external source unreachable" — degraded path.
_DEGRADATION_EXC: tuple[type[BaseException], ...] = (
    httpx.HTTPError,
    RetryError,
    TimeoutError,
    OSError,
)


def _bbox_centroid(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    """Return ``(lon, lat)`` of the centroid of an EPSG:4326 bbox.

    ``bbox`` is ``(min_lon, min_lat, max_lon, max_lat)``.
    """
    min_lon, min_lat, max_lon, max_lat = bbox
    return ((min_lon + max_lon) / 2.0, (min_lat + max_lat) / 2.0)


def _maybe_float(seq: list[Any], i: int) -> float | None:
    if i >= len(seq):
        return None
    v = seq[i]
    return float(v) if v is not None else None


def _precipitation_all_null(payload: dict[str, Any]) -> bool:
    precip = (payload.get("hourly") or {}).get("precipitation") or []
    return all(v is None for v in precip)


def _parse_hourly(payload: dict[str, Any]) -> list[WeatherSample]:
    hourly = payload.get("hourly") or {}
    times: list[str] = list(hourly.get("time") or [])
    precip = list(hourly.get("precipitation") or [])
    sm07 = list(hourly.get("soil_moisture_0_to_7cm") or [])
    sm728 = list(hourly.get("soil_moisture_7_to_28cm") or [])
    snowfall = list(hourly.get("snowfall") or [])
    snow_depth = list(hourly.get("snow_depth") or [])
    temp = list(hourly.get("temperature_2m") or [])
    rh = list(hourly.get("relative_humidity_2m") or [])
    wind = list(hourly.get("wind_speed_10m") or [])

    out: list[WeatherSample] = []
    for i, ts in enumerate(times):
        # Un ``null`` resta ``None``: farne 0,0 mm dipingeva asciutta la coda
        # mancante della finestra e chiudeva il cancello d'innesco (#857).
        precip_v = _maybe_float(precip, i)
        parsed = datetime.fromisoformat(ts)
        if parsed.tzinfo is None:
            # Open-Meteo returns naive timestamps in the requested timezone
            # (we always request UTC). Attach UTC explicitly so downstream
            # comparisons with aware datetimes work.
            parsed = parsed.replace(tzinfo=UTC)
        out.append(
            WeatherSample(
                timestamp=parsed,
                precipitation_mm=precip_v,
                soil_moisture_0_7_cm=_maybe_float(sm07, i),
                soil_moisture_7_28_cm=_maybe_float(sm728, i),
                snowfall_cm=_maybe_float(snowfall, i),
                snow_depth_m=_maybe_float(snow_depth, i),
                temperature_c=_maybe_float(temp, i),
                relative_humidity_pct=_maybe_float(rh, i),
                wind_speed_kmh=_maybe_float(wind, i),
            )
        )
    return out


class OpenMeteoHttpClient:
    """Concrete :class:`OpenMeteoClient` Protocol implementation."""

    def __init__(self, *, http_client: httpx.AsyncClient | None = None) -> None:
        self._http = http_client

    async def _client(self) -> httpx.AsyncClient:
        return self._http if self._http is not None else await SharedHttpClient.get()

    async def get_meteo_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
        use_archive: bool = False,
        model: str | None = None,
    ) -> MeteoSnapshot | None:
        """Fetch hourly weather + soil-moisture for ``[window_start, window_end]``.

        ``use_archive=True`` routes the request to the ERA5 archive API instead
        of the forecast API — required for historical windows (e.g. the
        backtest replay), which the forecast endpoint rejects with HTTP 400.

        ``model`` sostituisce il modello configurato: lo passa la ridondanza
        dello sweep quando ripiega (#859).

        Returns ``None`` on terminal HTTP failure (graceful degradation).
        """
        lon, lat = _bbox_centroid(bbox)
        params: dict[str, Any] = {
            "latitude": lat,
            "longitude": lon,
            "hourly": ",".join(HOURLY_VARS),
            "start_date": window_start.date().isoformat(),
            "end_date": window_end.date().isoformat(),
            "timezone": "UTC",
        }
        if (chosen := model or weather_model()) is not None:
            params["models"] = chosen
        url = archive_url() if use_archive else forecast_url()
        source = "open-meteo:archive" if use_archive else "open-meteo:forecast"

        log.info(
            "openmeteo.snapshot.fetch",
            aoi_id=aoi_id,
            lon=lon,
            lat=lat,
            window_start=window_start.isoformat(),
            window_end=window_end.isoformat(),
            source=source,
        )
        try:
            resp = await timed_get(
                url, client=await self._client(), params=params, call="openmeteo.snapshot"
            )
        except _DEGRADATION_EXC as exc:
            log.warning(
                "integration.degraded",
                label="openmeteo.snapshot",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return None

        payload = resp.json()
        samples = _parse_hourly(payload)
        samples = [s for s in samples if window_start <= s.timestamp <= window_end]

        return MeteoSnapshot(
            centroid_lon=lon,
            centroid_lat=lat,
            window_start=window_start,
            window_end=window_end,
            samples=samples,
            source=source,
            api_version=str(payload.get("generationtime_ms", "")) or None,
        )

    async def get_api(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> dict[str, float]:
        """Return total precipitation in mm over the trailing ``days`` ending at ``as_of``.

        ERA5 reanalysis via the archive API. Returns ``{"api_<days>d": total_mm}``;
        empty dict on terminal failure (degraded).
        """
        lon, lat = _bbox_centroid(bbox)
        end = as_of
        start = end - timedelta(days=days - 1)
        params: dict[str, Any] = {
            "latitude": lat,
            "longitude": lon,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "daily": "precipitation_sum",
            "timezone": "UTC",
        }
        if (chosen := weather_model()) is not None:
            params["models"] = chosen

        log.info(
            "openmeteo.api.fetch",
            aoi_id=aoi_id,
            lon=lon,
            lat=lat,
            days=days,
            as_of=as_of.isoformat(),
        )
        try:
            resp = await timed_get(
                archive_url(), client=await self._client(), params=params, call="openmeteo.api"
            )
        except _DEGRADATION_EXC as exc:
            log.warning(
                "integration.degraded",
                label="openmeteo.api",
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return {}

        payload = resp.json()
        daily = payload.get("daily") or {}
        precips = list(daily.get("precipitation_sum") or [])
        total = float(sum(p for p in precips if p is not None))
        return {f"api_{days}d": total}

    async def get_rainfall_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        batch_size: int = 100,
        model: str | None = None,
        use_archive: bool = True,
        with_soil: bool = False,
        require_precipitation: bool = False,
    ) -> list[list[WeatherSample]]:
        """Hourly precipitation for many ``(lon, lat)`` nodes in one batch.

        ``with_soil`` adds the 0-7 cm soil moisture to each sample: the
        landslide backtest needs it per node to replay the antecedent
        wetness the operational sweep reads (#122).

        ``use_archive=True`` (default — the backtest) reads the reanalysis
        archive; ``model`` selects it (``"cerra"`` = 5.5 km Copernicus regional
        reanalysis, measured median capture of gauge-observed triggering rain
        0.84 vs ERA5's 0.71). ``use_archive=False`` reads the forecast API
        (recent past + nowcast) — the operational monitoring path.

        Returns one hourly precipitation series per input node, in the same
        order. Nodes that fail to fetch degrade to an empty series (never
        raises). Callers give each grid cell the rainfall of its nearest node
        instead of a single AOI-centroid series.

        ``require_precipitation`` turns a node whose precipitation is null at
        every hour into an empty series. Un'istanza Open-Meteo propria risponde
        così per un modello che non ha sincronizzato (``cerra`` in archivio,
        #833). Il parser tiene ogni ``null`` come ora non misurata (#857), ma
        una serie tutta non misurata è un nodo senza risposta, e lo si dice.
        """
        return await self._hourly_grid(
            nodes=nodes,
            variables=("precipitation", "soil_moisture_0_to_7cm")
            if with_soil
            else ("precipitation",),
            window_start=window_start,
            window_end=window_end,
            batch_size=batch_size,
            model=model,
            use_archive=use_archive,
            label="openmeteo.rainfall_grid",
            require_precipitation=require_precipitation,
        )

    async def get_rain_outlook(
        self, *, lon: float, lat: float, hours: int = 48
    ) -> dict[str, float] | None:
        """La pioggia delle prossime ``hours`` ore su un punto: totale e picco.

        Per il riquadro della cella (#159), che prima chiedeva la stessa cosa
        all'API pubblica dal browser — consumando il tetto giornaliero che
        l'istanza propria esiste per non consumare. Passa dalla previsione
        configurata (``forecast_url``), come il punteggio. ``None`` quando la
        fonte non risponde: nessuna pioggia e nessun dato sono due risposte
        diverse.
        """
        # Dall'ora in corso, ``hours`` campioni orari esatti.
        inizio = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        fine = inizio + timedelta(hours=hours)
        serie = await self.get_rainfall_grid(
            nodes=[(lon, lat)], window_start=inizio, window_end=fine, use_archive=False
        )
        finestra = [s for s in (serie[0] if serie else []) if inizio <= s.timestamp < fine]
        campioni = [s.precipitation_mm for s in finestra if s.precipitation_mm is not None]
        if not campioni:
            return None
        # ``missing_hours`` (#857): con ore mancanti il totale è un minimo, non
        # la pioggia prevista, e il riquadro deve poterlo dire.
        return {
            "total_mm": float(sum(campioni)),
            "peak_mmh": float(max(campioni)),
            "missing_hours": float(hours - len(campioni)),
        }

    async def get_rain_by_model(
        self, *, lon: float, lat: float, models: tuple[str, ...], hours: int = 72
    ) -> list[ModelRain] | None:
        """La pioggia delle prossime ``hours`` ore su un punto, modello per modello.

        La previsione del punteggio legge un modello solo, e la forbice fra i
        modelli non si vede: su Trieste, il 6 ottobre 2026, da 29 mm (GFS) a
        93 mm (ECMWF IFS) nelle stesse 72 ore. Una sola richiesta per tutti i
        modelli, alla previsione configurata. Un modello per voce richiesta,
        nello stesso ordine: uno che non copre il punto o l'orizzonte ha
        ``mm=None`` e il motivo, mai zero (#859: sull'istanza propria ICON
        spariva senza che nessuno lo sapesse). ``None`` quando la fonte non
        risponde.
        """
        params: dict[str, Any] = {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "hourly": "precipitation",
            "forecast_hours": hours,
            "models": ",".join(models),
            "timezone": "UTC",
        }
        try:
            resp = await timed_get(
                forecast_url(),
                client=await self._client(),
                params=params,
                call="openmeteo.rain_by_model",
            )
        except _DEGRADATION_EXC as exc:
            log.warning("integration.degraded", label="openmeteo.rain_by_model", error=str(exc))
            return None
        if resp.is_error:
            # Un 400 («modello sconosciuto») non è una serie vuota: è la fonte che rifiuta.
            log.warning(
                "integration.degraded",
                label="openmeteo.rain_by_model",
                error=f"HTTP {resp.status_code}",
            )
            return None
        hourly = resp.json().get("hourly") or {}
        out: list[ModelRain] = []
        for model in models:
            valori = (hourly.get(f"precipitation_{model}") or [])[:hours]
            valide = sum(v is not None for v in valori)
            if valide == hours:
                out.append(ModelRain(model=model, mm=float(sum(valori)), valid_hours=valide))
            else:
                reason: Literal["empty", "gappy"] = "empty" if valide == 0 else "gappy"
                out.append(ModelRain(model=model, mm=None, valid_hours=valide, reason=reason))
        if all(m.mm is None for m in out):
            log.warning("integration.degraded", label="openmeteo.rain_by_model", error="no model")
        return out

    async def get_daily_rain_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        start: date,
        end: date,
    ) -> list[list[float | None]]:
        """La pioggia giornaliera dall'archivio, per più nodi in una richiesta.

        Giornaliera e non oraria: dieci anni orari per cento nodi sono quasi
        nove milioni di numeri in una risposta, giornalieri sono 365 mila. Per
        la climatologia delle somme su tre giorni basta il giorno. Un nodo
        senza risposta torna come lista vuota.
        """
        params: dict[str, Any] = {
            "latitude": ",".join(f"{lat:.4f}" for _, lat in nodes),
            "longitude": ",".join(f"{lon:.4f}" for lon, _ in nodes),
            "daily": "precipitation_sum",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "timezone": "UTC",
        }
        try:
            resp = await timed_get(
                archive_url(),
                client=await self._client(),
                params=params,
                call="openmeteo.daily_rain_grid",
            )
        except _DEGRADATION_EXC as exc:
            log.warning("integration.degraded", label="openmeteo.daily_rain_grid", error=str(exc))
            return [[] for _ in nodes]
        payload = resp.json()
        risultati = payload if isinstance(payload, list) else [payload]
        out: list[list[float | None]] = []
        for nodo in risultati:
            valori = (nodo.get("daily") or {}).get("precipitation_sum") or []
            out.append([None if v is None else float(v) for v in valori])
        return out

    async def get_fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        batch_size: int = 100,
        use_archive: bool = True,
    ) -> list[list[WeatherSample]]:
        """The four FWI inputs for many nodes in one batch (#61).

        Same shape as :meth:`get_rainfall_grid`, four variables instead of
        one. Separate from the snapshot path because the FWI chain is driven
        by weather at Open-Meteo's ~9 km resolution: computing it per node and
        giving each cell its nearest one is both cheaper and physically right,
        the same reasoning the rainfall grid already follows.
        """
        return await self._hourly_grid(
            nodes=nodes,
            variables=(
                "temperature_2m",
                "relative_humidity_2m",
                "wind_speed_10m",
                "precipitation",
            ),
            window_start=window_start,
            window_end=window_end,
            batch_size=batch_size,
            model=None,
            use_archive=use_archive,
            label="openmeteo.fire_weather_grid",
        )

    async def _hourly_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        variables: tuple[str, ...],
        window_start: datetime,
        window_end: datetime,
        batch_size: int,
        model: str | None,
        use_archive: bool,
        label: str,
        require_precipitation: bool = False,
    ) -> list[list[WeatherSample]]:
        url = archive_url() if use_archive else forecast_url()
        out: list[list[WeatherSample]] = []
        for i in range(0, len(nodes), batch_size):
            batch = nodes[i : i + batch_size]
            params: dict[str, Any] = {
                "latitude": ",".join(f"{lat:.4f}" for _, lat in batch),
                "longitude": ",".join(f"{lon:.4f}" for lon, _ in batch),
                "hourly": ",".join(variables),
                "start_date": window_start.date().isoformat(),
                "end_date": window_end.date().isoformat(),
                "timezone": "UTC",
            }
            chosen = model or weather_model()
            if chosen:
                params["models"] = chosen
            try:
                resp = await timed_get(url, client=await self._client(), params=params, call=label)
            except _DEGRADATION_EXC as exc:
                log.warning("integration.degraded", label=label, error=str(exc))
                out.extend([] for _ in batch)
                continue
            payload = resp.json()
            # A single-node request returns an object, not a list.
            results = payload if isinstance(payload, list) else [payload]
            for node_payload in results:
                if require_precipitation and _precipitation_all_null(node_payload):
                    log.warning(
                        "integration.degraded", label=label, reason="precipitation_all_null"
                    )
                    out.append([])
                    continue
                out.append(_parse_hourly(node_payload))
        return out
