"""Le richieste della pagina «Meteo» (#861) e del canary ``weather-check`` (#862).

Tre letture, tutte in sola lettura e tutte da :mod:`limen.integrations._http`:

- il canary: per ogni consumatore le sue variabili con i suoi modelli;
- la fine dei dati di ogni modello sull'endpoint di previsione configurato,
  una richiesta per tutti i modelli;
- l'ultima corsa di ogni modello dal ``static/meta.json`` del bucket da cui
  l'istanza sincronizza: l'istanza 1.6 non espone i metadati (misurato il
  7/12/2026, ``/data/<dominio>/static/meta.json`` risponde 404 sulla 8085).

Il rapporto sta in ``app_cache`` per :data:`CACHE_TTL_SECONDS`: una pagina
pubblica non deve tradurre ogni visita in quindici richieste all'istanza.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

import httpx
from tenacity import RetryError

from limen.config.settings import get_settings
from limen.core import weather_intelligence as rules
from limen.core.logging import get_logger
from limen.core.weather_canary import Probe, ProbeResult, build_probes, count_series
from limen.data.caching.postgres_cache import DistributedCache
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.openmeteo.client import archive_url, forecast_url, weather_model
from limen.integrations.openmeteo.flood import flood_url, marine_url
from limen.integrations.openmeteo.previous_runs import SPREAD_MODELS

log = get_logger(__name__)

BUCKET_URL = "https://openmeteo.s3.amazonaws.com/data"
CACHE_KEY = "weather:status:v1"
#: Un quarto d'ora: le corse escono ogni 3-6 ore, e anche con gli URL pubblici
#: sono al più ~800 richieste al giorno a pagina sempre aperta.
CACHE_TTL_SECONDS = 900

#: Una sonda fallisce in fretta: un 429 o un 5xx isolato si riprova una volta.
_TENTATIVI = 2

_ENDPOINT_PATH = {
    "forecast": "/v1/forecast",
    "archive": "/v1/archive",
    "flood": "/v1/flood",
    "marine": "/v1/marine",
}

_ERRORS = (httpx.HTTPError, RetryError, TimeoutError, OSError, ValueError)

_lock = asyncio.Lock()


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
    except _ERRORS as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    result.seconds = time.monotonic() - started
    return result


async def fetch_run_meta(domain: str, client: httpx.AsyncClient) -> rules.RunMeta | None:
    """L'ultima corsa del dominio nel bucket; ``None`` se non si legge."""
    base = (get_settings().openmeteo.bucket_url or BUCKET_URL).rstrip("/")
    try:
        resp = await fetch_with_retry(
            "GET", f"{base}/{domain}/static/meta.json", client=client, max_attempts=_TENTATIVI
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError("meta", request=resp.request, response=resp)
        return rules.parse_meta(resp.json())
    except _ERRORS as exc:
        log.warning(
            "integration.degraded",
            label="openmeteo.bucket_meta",
            domain=domain,
            error_type=type(exc).__name__,
        )
        return None


async def fetch_data_until(
    models: list[str], url: str, client: httpx.AsyncClient
) -> dict[str, datetime | None] | None:
    """Fin dove arriva la pioggia di ogni modello sull'endpoint; ``None`` se
    l'endpoint non risponde."""
    if not models:
        return {}
    params = {
        "latitude": "41.1",
        "longitude": "16.8",
        "hourly": "precipitation",
        "models": ",".join(models),
        "past_days": "7",
        "forecast_days": "16",
        "timezone": "UTC",
        "timeformat": "unixtime",
    }
    try:
        resp = await fetch_with_retry(
            "GET", url, client=client, params=params, max_attempts=_TENTATIVI
        )
        if resp.status_code >= 400:
            raise httpx.HTTPStatusError("forecast", request=resp.request, response=resp)
        return rules.last_valid_times(resp.json(), models)
    except _ERRORS as exc:
        log.warning(
            "integration.degraded",
            label="openmeteo.data_until",
            error_type=type(exc).__name__,
        )
        return None


async def build_report(now: datetime | None = None) -> rules.WeatherReport:
    now = now or datetime.now(UTC)
    om = get_settings().openmeteo
    operational = weather_model()
    spread = list(SPREAD_MODELS)
    models = list(dict.fromkeys([*([operational] if operational else []), *spread]))
    domains = sorted({d for m in models if (d := rules.BUCKET_DOMAIN.get(m))})
    urls = resolve_urls(None)
    client = await SharedHttpClient.get()

    probes = build_probes(now, operational)
    metas, until, results = await asyncio.gather(
        asyncio.gather(*(fetch_run_meta(d, client) for d in domains)),
        fetch_data_until(models, urls["forecast"], client),
        asyncio.gather(*(run_probe(p, urls[p.endpoint], client) for p in probes)),
    )
    configured = {
        "forecast": om.forecast_url,
        "archive": om.archive_url,
        "flood": om.flood_url,
        "marine": om.marine_url,
    }
    return rules.WeatherReport(
        checked_at=now,
        operational_model=operational,
        spread_models=spread,
        models=rules.model_reports(
            operational, spread, dict(zip(domains, metas, strict=True)), until, now
        ),
        endpoints=[rules.EndpointReport(k, rules.host_kind(v)) for k, v in configured.items()],
        consumers=rules.consumer_reports(results),
    )


async def cached_report(cache: DistributedCache) -> dict[str, Any]:
    """Il rapporto da ``app_cache``, o rifatto e salvato.

    Un lock del processo evita che più visite a cache scaduta rifacciano le
    richieste insieme; fra processi diversi il costo è un rapporto in più.
    """
    hit = await cache.get_json(CACHE_KEY)
    if isinstance(hit, dict):
        return hit
    async with _lock:
        hit = await cache.get_json(CACHE_KEY)
        if isinstance(hit, dict):
            return hit
        # Stessa forma della lettura dalla cache (istanti come stringhe ISO),
        # così la prima visita e le successive ricevono lo stesso dizionario.
        report: dict[str, Any] = json.loads(json.dumps(asdict(await build_report()), default=str))
        await cache.set_json(CACHE_KEY, report, ttl_seconds=CACHE_TTL_SECONDS)
        return report
