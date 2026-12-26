"""Il profilo meteo (#862): da dove arriva ogni endpoint Open-Meteo.

Un interruttore solo, ``OPENMETEO__PROFILE``:

- ``autonomous``: previsione, archivio, portate e onde dall'istanza propria
  (``OPENMETEO__INSTANCE_URL``, default ``http://openmeteo:8080``);
- ``public``: le stesse quattro dall'API pubblica;
- vuoto: come prima della #862, un URL per endpoint (``OPENMETEO__*_URL``),
  vuoto ⇒ pubblico.

Impostato, il profilo **vince** sui quattro URL singoli: non esiste uno stato
con la previsione sull'istanza e l'archivio sull'API pubblica perché ci si è
dimenticati una riga. Gli URL singoli rimasti nel ``.env`` sono elencati in
:attr:`ResolvedProfile.ignored`, e ``limen weather-check`` li segnala.

Corse passate e previsioni storiche restano fuori dal profilo
(:data:`PUBLIC_ONLY`): l'istanza non le serve. Restano sull'API pubblica, o
sull'URL che l'operatore ha scritto a mano.

Modulo foglia: niente rete, solo impostazioni. Lo usano ``client`` e
``flood`` per gli URL, il canary e la pagina «Meteo» per dirlo.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from limen.config.settings import OpenMeteoSettings, get_settings

Endpoint = Literal["forecast", "archive", "flood", "marine", "previous_runs", "historical_forecast"]
ProfileName = Literal["public", "autonomous", "mixed"]

#: Gli endpoint pubblici: i default di un deployment che non ospita niente.
PUBLIC_URLS: dict[Endpoint, str] = {
    "forecast": "https://api.open-meteo.com/v1/forecast",
    "archive": "https://archive-api.open-meteo.com/v1/archive",
    "flood": "https://flood-api.open-meteo.com/v1/flood",
    "marine": "https://marine-api.open-meteo.com/v1/marine",
    "previous_runs": "https://previous-runs-api.open-meteo.com/v1/forecast",
    "historical_forecast": "https://historical-forecast-api.open-meteo.com/v1/forecast",
}

#: Quello che l'istanza propria serve davvero, misurato il 7/12/2026
#: (``docs/misure/weather-autonomy-audit.md``): previsione, archivio era5,
#: GloFAS (38/38 giorni) e onde (168/168 ore). Il profilo commuta questi.
INSTANCE_PATHS: dict[Endpoint, str] = {
    "forecast": "/v1/forecast",
    "archive": "/v1/archive",
    "flood": "/v1/flood",
    "marine": "/v1/marine",
}

#: Gli endpoint che il profilo non tocca, e perché. Restano pubblici anche
#: con ``autonomous``: puntarli all'istanza darebbe serie vuote senza errore.
PUBLIC_ONLY: dict[Endpoint, str] = {
    "previous_runs": (
        "l'istanza risponde 200 con precipitation_previous_dayN tutto null "
        "(7/12/2026, #855): resta l'API pubblica"
    ),
    "historical_forecast": (
        "stessa riserva delle corse passate; l'archivio proprio delle corse "
        "è limen weather-archive (#855)"
    ),
}

DEFAULT_INSTANCE_URL = "http://openmeteo:8080"
#: Il modello da nominare sull'istanza quando ``OPENMETEO__MODELS`` è vuoto:
#: l'unico sincronizzato che porta tutte le variabili dei consumatori
#: (``dwd_icon_eu`` si è fermato sul bucket il 30/11/2026).
AUTONOMOUS_MODEL = "ecmwf_ifs025"

_ENV: dict[Endpoint, str] = {
    "forecast": "OPENMETEO__FORECAST_URL",
    "archive": "OPENMETEO__ARCHIVE_URL",
    "flood": "OPENMETEO__FLOOD_URL",
    "marine": "OPENMETEO__MARINE_URL",
    "previous_runs": "OPENMETEO__PREVIOUS_RUNS_URL",
    "historical_forecast": "OPENMETEO__HISTORICAL_FORECAST_URL",
}


@dataclass(frozen=True, slots=True)
class ResolvedProfile:
    #: ``OPENMETEO__PROFILE``, o ``None`` se non è impostato.
    declared: Literal["public", "autonomous"] | None
    urls: dict[Endpoint, str]
    #: Le variabili ``OPENMETEO__*_URL`` impostate ma scavalcate dal profilo.
    ignored: tuple[str, ...]

    @property
    def name(self) -> ProfileName:
        """Il profilo effettivo: ``mixed`` solo senza ``OPENMETEO__PROFILE``,
        quando gli URL singoli puntano in parte all'istanza e in parte no."""
        if self.declared is not None:
            return self.declared
        own = {is_public_url(self.urls[e]) for e in INSTANCE_PATHS}
        if own == {True}:
            return "public"
        if own == {False}:
            return "autonomous"
        return "mixed"


def is_public_url(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host.endswith("open-meteo.com")


def instance_urls(base_url: str) -> dict[str, str]:
    """I quattro endpoint dell'istanza con radice ``base_url``."""
    base = base_url.rstrip("/")
    return {e: f"{base}{path}" for e, path in INSTANCE_PATHS.items()}


def _per_url(om: OpenMeteoSettings) -> dict[Endpoint, str | None]:
    return {
        "forecast": om.forecast_url,
        "archive": om.archive_url,
        "flood": om.flood_url,
        "marine": om.marine_url,
        "previous_runs": om.previous_runs_url,
        "historical_forecast": om.historical_forecast_url,
    }


def resolve(om: OpenMeteoSettings) -> ResolvedProfile:
    """Gli URL di ogni endpoint secondo il profilo. Pura."""
    singoli = _per_url(om)
    urls: dict[Endpoint, str] = {e: singoli[e] or PUBLIC_URLS[e] for e in PUBLIC_URLS}
    if om.profile is None:
        return ResolvedProfile(declared=None, urls=urls, ignored=())
    if om.profile == "autonomous":
        base = (om.instance_url or DEFAULT_INSTANCE_URL).rstrip("/")
        urls.update({e: f"{base}{path}" for e, path in INSTANCE_PATHS.items()})
    else:
        urls.update({e: PUBLIC_URLS[e] for e in INSTANCE_PATHS})
    ignored = tuple(_ENV[e] for e in INSTANCE_PATHS if singoli[e])
    return ResolvedProfile(declared=om.profile, urls=urls, ignored=ignored)


def current() -> ResolvedProfile:
    return resolve(get_settings().openmeteo)


def endpoint_url(endpoint: Endpoint) -> str:
    return current().urls[endpoint]


def on_instance(endpoint: Endpoint, om: OpenMeteoSettings | None = None) -> bool:
    """L'endpoint va a un'istanza propria (profilo o URL singolo)? Lo chiedono
    i passi che sull'API pubblica non si fanno, per non bruciarne il tetto."""
    resolved = resolve(om) if om is not None else current()
    return not is_public_url(resolved.urls[endpoint])


def operational_model(om: OpenMeteoSettings) -> str | None:
    """``OPENMETEO__MODELS``; con ``autonomous`` e niente modello, quello
    sincronizzato. L'API pubblica sceglie da sé (``best_match``)."""
    if om.models:
        return om.models
    return AUTONOMOUS_MODEL if om.profile == "autonomous" else None
