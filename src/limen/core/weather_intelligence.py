"""Le regole della pagina «Meteo» (#861): quali modelli usa Limen, se le loro
corse sono fresche, dove puntano gli endpoint, se ogni consumatore riceve dati.

Pure: niente rete né database. I dati li portano ``integrations.openmeteo.
weather_status`` (metadati delle corse, fine dei dati sull'istanza, canary),
la route li serve.

Un valore che non si conosce resta ``None`` e uno stato ignoto è
``unknown``: nessuno dei due si legge «ok». Il 30/11/2026 il bucket di
Open-Meteo ha smesso di pubblicare i domini DWD (audit #859): un modello
fermo deve dire «fermo dal …», non sparire né risultare in regola.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import urlsplit

from limen.core.weather_canary import ProbeResult
from limen.integrations.openmeteo.previous_runs import NOMI as MODEL_NAMES

ModelStatus = Literal["current", "stalled", "empty", "unknown"]
HostKind = Literal["own", "public"]
ModelRole = Literal["operational", "fallback", "spread"]

#: Il dominio del bucket Open-Meteo che porta la corsa di un modello delle
#: richieste. I ``*_seamless`` cuciono più domini: sull'Italia conta quello
#: europeo (o globale per GFS), e la pagina dice quale ha letto.
BUCKET_DOMAIN: dict[str, str] = {
    "ecmwf_ifs025": "ecmwf_ifs025",
    "ecmwf_aifs025_single": "ecmwf_aifs025_single",
    "dwd_icon_eu": "dwd_icon_eu",
    "icon_seamless": "dwd_icon_eu",
    "meteofrance_seamless": "meteofrance_arpege_europe",
    "gfs_seamless": "ncep_gfs025",
    # I nomi dei ripieghi dello sweep (#859): quelli dell'API e quelli del bucket.
    "icon_eu": "dwd_icon_eu",
    "icon_global": "dwd_icon",
    "dwd_icon": "dwd_icon",
    "gfs_global": "ncep_gfs025",
    "gfs025": "ncep_gfs025",
    "ncep_gfs025": "ncep_gfs025",
    "italia_meteo_arpae_icon_2i": "italia_meteo_arpae_icon_2i",
}

#: Una corsa è ferma quando è più vecchia di quattro intervalli di
#: aggiornamento del modello, e mai prima di un giorno: IFS (6 h) esce
#: circa 8 h dopo l'inizializzazione, quindi una corsa sana arriva a 14 h.
_STALE_INTERVALS = 4
_STALE_FLOOR = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class RunMeta:
    """Il ``static/meta.json`` di un dominio nel bucket: l'ultima corsa pubblicata."""

    initialised: datetime
    available: datetime | None
    data_end: datetime | None
    update_interval: timedelta | None


@dataclass(frozen=True, slots=True)
class ModelReport:
    id: str
    name: str
    roles: list[ModelRole]
    domain: str | None
    status: ModelStatus
    last_run: datetime | None
    run_available: datetime | None
    run_age_hours: float | None
    #: Ultima ora con un valore sull'endpoint di previsione configurato:
    #: è quello che i consumatori ricevono davvero.
    data_until: datetime | None
    #: Quando il modello è fermo, da quale corsa (o, senza metadati, fin
    #: dove arrivano i dati).
    stalled_since: datetime | None


@dataclass(frozen=True, slots=True)
class EndpointReport:
    id: str
    host: HostKind


@dataclass(frozen=True, slots=True)
class SeriesReport:
    series: str
    known: int
    total: int
    ok: bool


@dataclass(frozen=True, slots=True)
class ConsumerReport:
    name: str
    consumer: str
    endpoint: str
    required: bool
    models: list[str]
    ok: bool
    #: Il tipo d'errore (``HTTP 503``, ``ConnectError``): mai l'URL né il
    #: corpo della risposta.
    error: str | None
    series: list[SeriesReport]


@dataclass(frozen=True, slots=True)
class WeatherReport:
    checked_at: datetime
    operational_model: str | None
    spread_models: list[str]
    models: list[ModelReport]
    endpoints: list[EndpointReport]
    consumers: list[ConsumerReport]
    #: ``OPENMETEO__PROFILE`` effettivo (#862): ``mixed`` vuol dire URL
    #: singoli che puntano in parte all'istanza e in parte all'API pubblica.
    profile: Literal["public", "autonomous", "mixed"] = "public"
    #: Gli endpoint che restano pubblici con qualunque profilo.
    public_only: list[str] = field(default_factory=list)
    #: I ripieghi dello sweep dopo il modello operativo, in ordine (#859).
    fallback_models: list[str] = field(default_factory=list)
    #: I modelli della forbice con la corsa ferma: la scheda cella li toglie
    #: dalla forbice e lo dice (#859).
    spread_excluded: list[str] = field(default_factory=list)


def host_kind(configured_url: str | None) -> HostKind:
    """Istanza propria se l'URL è impostato e non è di open-meteo.com.

    Vuoto vuol dire API pubblica (``OPENMETEO__*_URL``); l'URL non esce.
    """
    if not configured_url:
        return "public"
    host = (urlsplit(configured_url).hostname or "").lower()
    return "public" if host.endswith("open-meteo.com") else "own"


def parse_meta(payload: object) -> RunMeta | None:
    """Il ``meta.json`` del bucket, o ``None`` se non ha l'inizializzazione."""
    if not isinstance(payload, dict):
        return None

    def ts(key: str) -> datetime | None:
        v = payload.get(key)
        return datetime.fromtimestamp(v, UTC) if isinstance(v, int | float) and v > 0 else None

    init = ts("last_run_initialisation_time")
    if init is None:
        return None
    step = payload.get("update_interval_seconds")
    return RunMeta(
        initialised=init,
        available=ts("last_run_availability_time"),
        data_end=ts("data_end_time"),
        update_interval=timedelta(seconds=step) if isinstance(step, int) and step > 0 else None,
    )


def last_valid_times(payload: object, models: Iterable[str]) -> dict[str, datetime | None]:
    """L'ultima ora con un valore di pioggia per modello, da una risposta
    ``timeformat=unixtime``. Un modello senza valori ha ``None``; un modello
    assente dalla mappa è uno di cui la risposta non dice niente."""
    models = list(models)
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    if not isinstance(hourly, dict):
        return {}
    times = hourly.get("time")
    if not isinstance(times, list):
        return {}
    out: dict[str, datetime | None] = {}
    for m in models:
        key = "precipitation" if len(models) == 1 else f"precipitation_{m}"
        values = hourly.get(key)
        if not isinstance(values, list):
            continue
        last = None
        for t, v in zip(times, values, strict=False):
            if v is not None and isinstance(t, int | float):
                last = t
        out[m] = datetime.fromtimestamp(last, UTC) if last is not None else None
    return out


def stale_after(meta: RunMeta) -> timedelta:
    step = meta.update_interval
    return max(_STALE_FLOOR, step * _STALE_INTERVALS) if step else _STALE_FLOOR


def run_stalled(meta: RunMeta, now: datetime) -> bool:
    """La corsa è più vecchia di :func:`stale_after`: il modello è fermo."""
    return now - meta.initialised > stale_after(meta)


def model_status(
    meta: RunMeta | None,
    answered: bool,
    data_until: datetime | None,
    now: datetime,
) -> tuple[ModelStatus, datetime | None]:
    """Lo stato del modello e, se è fermo, da quando.

    - ``stalled``: la corsa è più vecchia di :func:`stale_after` (prima di
      tutto: ICON-EU fermo dal 30/11 non ha più valori, ma è fermo, non
      «vuoto»), o i dati dell'endpoint finiscono prima di adesso (il
      sincronizzatore non segue);
    - ``empty``: l'endpoint ha risposto e non ha un valore del modello;
    - ``current``: corsa recente **e** dati oltre adesso — servono entrambi;
    - ``unknown``: manca l'una o l'altra notizia.
    """
    if meta is not None and run_stalled(meta, now):
        return "stalled", meta.initialised
    if answered and data_until is None:
        return "empty", None
    if data_until is not None and data_until <= now:
        return "stalled", meta.initialised if meta is not None else data_until
    if meta is not None and data_until is not None:
        return "current", None
    return "unknown", None


def model_reports(
    operational: str | None,
    spread: Iterable[str],
    metas: Mapping[str, RunMeta | None],
    data_until: Mapping[str, datetime | None] | None,
    now: datetime,
    fallback: Iterable[str] = (),
) -> list[ModelReport]:
    """Un rapporto per modello: operativo, poi i ripieghi, poi la forbice.

    ``metas`` è per dominio del bucket; ``data_until`` per modello, ``None``
    se la richiesta all'endpoint non ha risposto.
    """
    roles: dict[str, list[ModelRole]] = {}
    if operational:
        roles[operational] = ["operational"]
    for m in fallback:
        roles.setdefault(m, []).append("fallback")
    for m in spread:
        roles.setdefault(m, []).append("spread")
    out: list[ModelReport] = []
    for m, r in roles.items():
        domain = BUCKET_DOMAIN.get(m)
        meta = metas.get(domain) if domain else None
        answered = data_until is not None and m in data_until
        until = data_until.get(m) if data_until is not None else None
        status, since = model_status(meta, answered, until, now)
        out.append(
            ModelReport(
                id=m,
                name=MODEL_NAMES.get(m, m),
                roles=r,
                domain=domain,
                status=status,
                last_run=meta.initialised if meta else None,
                run_available=meta.available if meta else None,
                run_age_hours=(
                    round((now - meta.initialised).total_seconds() / 3600, 1) if meta else None
                ),
                data_until=until,
                stalled_since=since,
            )
        )
    return out


def error_kind(error: str | None) -> str | None:
    """``HTTP 503`` o il nome dell'eccezione: il resto (URL, corpo) resta nei log."""
    if error is None:
        return None
    head = error.split(":", 1)[0].strip()
    return head[:40] or "error"


def consumer_reports(results: Iterable[ProbeResult]) -> list[ConsumerReport]:
    return [
        ConsumerReport(
            name=r.probe.name,
            consumer=r.probe.consumer,
            endpoint=r.probe.endpoint,
            required=r.probe.required,
            models=list(r.probe.models),
            ok=r.ok,
            error=error_kind(r.error),
            series=[SeriesReport(c.series, c.known, c.total, c.ok) for c in r.counts],
        )
        for r in results
    ]


@dataclass(frozen=True, slots=True)
class SweepWeatherRun:
    """La provenienza meteo dell'ultima corsa dello sweep per regione e pericolo."""

    aoi_id: str
    hazard: str | None
    at: datetime | None
    #: ``ctx.notes["meteo"]`` com'è: ``model``, e con un ripiego ``primary`` e
    #: ``skipped``; a catena esaurita ``model`` è ``None``.
    meteo: Mapping[str, object]


def _skipped(meteo: Mapping[str, object]) -> list[dict[str, str]]:
    raw = meteo.get("skipped")
    if not isinstance(raw, list):
        return []
    return [
        {"model": str(s["model"]), "reason": str(s["reason"])}
        for s in raw
        if isinstance(s, Mapping) and "model" in s and "reason" in s
    ]


def sweep_weather(runs: Iterable[SweepWeatherRun]) -> dict[str, Any]:
    """Il modello meteo che lo sweep ha usato davvero, per regione e pericolo (#859).

    ``fallback`` vuol dire che il primario è stato saltato (``skipped`` dice
    perché: ``stalled_run``, ``empty``, ``stale_data``) e un altro modello ha
    risposto; ``measured`` falso vuol dire catena esaurita, cioè nessuna
    pioggia: «non misurato», non zero.
    """
    regions: list[dict[str, Any]] = []
    for r in sorted(runs, key=lambda r: (r.aoi_id, r.hazard or "")):
        model = r.meteo.get("model")
        skipped = _skipped(r.meteo)
        measured = model is not None
        regions.append(
            {
                "aoi_id": r.aoi_id,
                "hazard": r.hazard,
                "at": r.at.isoformat() if r.at is not None else None,
                "model": model,
                "primary": r.meteo.get("primary", model) if skipped else model,
                "fallback": measured and bool(skipped),
                "measured": measured,
                "skipped": skipped,
            }
        )
    return {
        "models": sorted({str(x["model"]) for x in regions if x["model"] is not None}),
        "fallback": any(x["fallback"] for x in regions),
        "unmeasured": sum(1 for x in regions if not x["measured"]),
        "regions": regions,
    }
