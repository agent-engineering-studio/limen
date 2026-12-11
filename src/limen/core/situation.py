"""La situazione di un'area: il contratto in sola lettura per OpenDecision (#768).

Un documento versionato (``limen.situation`` 1.1) che dice, per ogni pericolo
abilitato, la classe di adesso e il picco previsto nelle 72 ore, se il dato
mancava («non misurato» non è «nessun pericolo»), l'allerta ufficiale DPC
della zona, l'esposizione ISPRA, gli eventi verificati nel comune, da dove
viene ogni numero e l'avvertenza che non è un'allerta.

**Nessun numero nuovo.** Il costruttore è puro e copia ciò che i repo già
restituiscono alla mappa (``comune_detail``, ``comune_timing``, il registro
delle verifiche): una classe non misurata esce ``None``, mai con il suo
punteggio, e un pericolo senza righe previsionali esce senza picco, con la
nota che lo stato previsionale tiene solo le celle da Moderato in su.

Lo schema JSON del contratto è ``docs/contracts/situation-<VERSION>.schema.json``,
generato da :class:`Situation`: un test lo confronta, così un cambio della
forma è sempre una scelta (e un cambio di versione), mai un effetto
collaterale.

**Versioni.** Un campo o un tipo di oggetto in più, che un lettore della
versione precedente può ignorare, alza la minore; un campo tolto, rinominato
o con un altro significato alza la maggiore. Gli schemi delle versioni
passate restano in ``docs/contracts`` come erano.

* 1.0 — il comune (``kind: "comune"``, codice ISTAT).
* 1.1 — anche la **cella** (``kind: "cell"``, l'id della griglia da 1 km) e la
  **regione** (``kind: "aoi"``), con le stesse classi lette da
  ``latest_risk`` / ``latest_forecast`` (``data.repos.situation_repo``);
  ``object.area`` (geocodice ISTAT, poligono della cella o cerchio della
  regione, per il CAP di ``on_decision``); ``current.cells`` e
  ``current.unmeasured_cells`` per la regione. Allerta DPC, esposizione ISPRA
  ed eventi verificati restano del comune: per una cella o una regione sono
  ``null`` (non cercati), mai una lista vuota che si leggerebbe «nessuno».
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.config.settings import Settings, get_settings
from limen.core.eventi import AVVERTENZA, attribuzione
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.caching.postgres_cache import DistributedCache

log = get_logger(__name__)

FORMAT: Literal["limen.situation"] = "limen.situation"
VERSION: Literal["1.1"] = "1.1"

AOI_CACHE_KEY = "situation:aoi:v1"
#: Quanto può invecchiare la previsione di una regione tra uno sweep e l'altro;
#: lo stesso ``max-age`` che l'endpoint dà ai client.
AOI_CACHE_TTL_SECONDS = 300

HAZARD_LABEL_IT: dict[str, str] = {
    HazardType.LANDSLIDE.value: "Frana",
    HazardType.FLOOD.value: "Alluvione",
    HazardType.WILDFIRE.value: "Incendio boschivo",
}
LEVEL_LABEL_IT: dict[str, str] = {
    "None": "nessuno",
    "Low": "basso",
    "Moderate": "moderato",
    "High": "alto",
    "VeryHigh": "molto alto",
}

DISCLAIMER = (
    "Limen non è un sistema di allertamento ufficiale: le classi sono stime di "
    "pericolo calcolate da un modello, non valutano esposizione né danni e non "
    "sostituiscono i bollettini. Per allerte e decisioni fanno fede la Protezione "
    "Civile nazionale e i Centri Funzionali regionali."
)
FORECAST_NOTE_EMPTY = (
    "Nessuna cella del comune prevista da Moderato in su nelle prossime 72 ore: lo "
    "stato previsionale tiene solo le celle sopra soglia."
)

FORECAST_NOTE_NO_ROWS = (
    "Nessuna riga previsionale valida: senza righe una previsione tutta sotto soglia e una "
    "corsa che non è girata si leggono uguali, quindi non è una conferma di quiete."
)
FORECAST_NOTE_UNMEASURED_CELL = (
    "La previsione della cella nelle prossime 72 ore non è misurata: mancava il dato, non è quiete."
)

ObjectKind = Literal["comune", "cell", "aoi"]

#: Per tipo di oggetto: dove sta il picco, e che cosa vuol dire non averlo.
_FORECAST_NOTES: dict[str, tuple[str, str]] = {
    "comune": ("Il picco fra +24, +48 e +72 h sulle celle del comune.", FORECAST_NOTE_EMPTY),
    "cell": (
        "Il picco fra +24, +48 e +72 h sulla cella.",
        "La cella non è prevista da Moderato in su nelle prossime 72 ore: lo stato "
        "previsionale tiene solo le celle sopra soglia.",
    ),
    "aoi": (
        "Il picco fra +24, +48 e +72 h sulle celle della regione.",
        "Nessuna cella della regione prevista da Moderato in su nelle prossime 72 ore: lo "
        "stato previsionale tiene solo le celle sopra soglia.",
    ),
}

DPC_SOURCE_LABEL = "Dipartimento della Protezione Civile — bollettino di criticità"
DPC_SOURCE_URL = "https://github.com/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica"
ISPRA_SOURCE_LABEL = "ISPRA IdroGEO — indicatori di rischio del comune"
ISPRA_SOURCE_URL = "https://idrogeo.isprambiente.it"
GLOFAS_SOURCE_LABEL = "Copernicus Emergency Management Service — GloFAS"
GLOFAS_SOURCE_URL = "https://global-flood.emergency.copernicus.eu"
LIMEN_SOURCE_LABEL = "Limen — stima di pericolo per il comune"
LIMEN_SOURCE_LABELS: dict[str, str] = {
    "comune": LIMEN_SOURCE_LABEL,
    "cell": "Limen — stima di pericolo per la cella da 1 km",
    "aoi": "Limen — stima di pericolo per la regione",
}
#: Il formato dell'id per tipo di oggetto.
ID_PATTERNS: dict[str, str] = {
    "comune": r"^\d{6}$",
    "cell": r"^[a-z][a-z0-9-]{0,63}\|\d+\|\d+$",
    "aoi": r"^[a-z][a-z0-9-]{0,63}$",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Circle(_Model):
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)
    radius_km: float = Field(gt=0)


class SituationArea(_Model):
    """Dove sta l'oggetto, nella forma che un CAP sa dire: uno solo dei tre."""

    istat_code: str | None = Field(default=None, description="Il comune: il suo codice ISTAT.")
    polygon: list[tuple[float, float]] | None = Field(
        default=None,
        min_length=4,
        description="La cella: l'anello esterno chiuso, coppie [lon, lat] in EPSG:4326.",
    )
    circle: Circle | None = Field(
        default=None, description="La regione: il cerchio minimo che la contiene."
    )


class SituationObject(_Model):
    """L'oggetto, con ``kind`` e ``id`` come nel protocollo di OpenDecision."""

    kind: ObjectKind = "comune"
    id: str = Field(
        min_length=1,
        max_length=200,
        description="Codice ISTAT del comune, id della cella (aoi|riga|colonna) o id della "
        "regione.",
    )
    label: str
    url: str = Field(description="La pagina pubblica dell'oggetto su Limen.")
    area: SituationArea | None = None

    @model_validator(mode="after")
    def _id_per_kind(self) -> SituationObject:
        if re.fullmatch(ID_PATTERNS[self.kind], self.id) is None:
            raise ValueError(f"id non valido per kind {self.kind!r}")
        return self


class CurrentState(_Model):
    measured: bool = Field(
        description="Falso quando mancava un dato in ingresso: non vuol dire nessun pericolo."
    )
    level: str | None = Field(
        description="RiskLevel della cella peggiore; null se non misurato.",
    )
    score: float | None = Field(description="Punteggio della cella peggiore; null se non misurato.")
    computed_at: datetime | None = None
    cells: int | None = Field(
        default=None, ge=0, description="Regione: le celle della griglia; null altrimenti."
    )
    unmeasured_cells: int | None = Field(
        default=None,
        ge=0,
        description="Regione: le celle senza il dato, fuori da classe e punteggio; null "
        "altrimenti.",
    )


class ForecastPeak(_Model):
    level: str
    score: float
    horizon_h: int
    target_at: datetime


class HazardSituation(_Model):
    hazard: str
    label: str
    current: CurrentState
    forecast_72h: ForecastPeak | None = Field(
        description="Il picco previsto su +24/+48/+72 h; null se nessuna cella è prevista "
        "da Moderato in su (vedi forecast_note)."
    )
    forecast_run_at: datetime | None = None
    forecast_unmeasured_cells: int = Field(
        ge=0, description="Celle previste senza il dato: non contano come «sotto Moderato»."
    )
    forecast_note: str
    attribution: str | None = None


class OfficialAlertDay(_Model):
    valid_on: str
    level: int = Field(ge=0, le=3, description="0 nessuna, 1 gialla, 2 arancione, 3 rossa.")


class OfficialAlert(_Model):
    zone: str
    issued_at: datetime
    today: OfficialAlertDay | None = None
    tomorrow: OfficialAlertDay | None = None
    source_label: str = DPC_SOURCE_LABEL
    source_url: str = DPC_SOURCE_URL


class Exposure(_Model):
    residents: int | None = None
    residents_landslide_p3p4: int | None = None
    residents_hydraulic_p2: int | None = None
    updated: str
    licence: str | None = None
    attribution: str | None = None
    source_label: str = ISPRA_SOURCE_LABEL
    source_url: str = ISPRA_SOURCE_URL


class VerifiedEvent(_Model):
    slug: str
    hazard: str
    outcome: str = Field(description="anticipata, contemporanea, mancata o non_verificabile.")
    event_at: datetime
    place: str
    source_urls: list[str]


class Source(_Model):
    label: str
    url: str


class Situation(_Model):
    format: Literal["limen.situation"] = FORMAT
    version: Literal["1.1"] = VERSION
    generated_at: datetime
    limen_version: str
    object: SituationObject
    aoi_id: str
    attention: float | None = Field(
        description="L'indice di attenzione sui pericoli misurati; null se nessuno lo è. "
        "Si calcola per comune: per una cella o una regione è sempre null."
    )
    forecast_attention: float | None = None
    hazards: list[HazardSituation]
    official_alert: OfficialAlert | None = None
    exposure: Exposure | None = None
    verified_events: list[VerifiedEvent] | None = Field(
        description="Gli eventi verificati nel comune; null per una cella o una regione "
        "(il registro si legge per comune), mai una lista vuota al suo posto."
    )
    verified_events_window_days: int | None
    sources: list[Source]
    attributions: list[str]
    disclaimer: str = DISCLAIMER
    opendecision_url: str | None = Field(
        default=None,
        description="Apre in OpenDecision una decisione su questo oggetto (solo un link: "
        "la decisione e la firma restano dell'operatore). Null se non configurato.",
    )


def situation_schema() -> dict[str, Any]:
    """Lo schema JSON del contratto, quello pubblicato in ``docs/contracts``."""
    schema = Situation.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = f"{FORMAT} {VERSION}"
    return schema


def public_base_url(settings: Settings) -> str:
    """L'indirizzo pubblico di Limen: quello dell'installazione, se c'è."""
    return (settings.pubblico.url.strip() or settings.alert.map_base_url).rstrip("/")


def comune_url(base_url: str, istat_code: str) -> str:
    return f"{base_url}/#/workspace/dossier/{quote(istat_code, safe='')}"


def cell_url(base_url: str, cell_id: str, lon: float, lat: float) -> str:
    """Il link della scheda di una cella sulla mappa (``#/dashboard?cella=…``)."""
    query = urlencode({"cella": cell_id, "lon": f"{lon:.5f}", "lat": f"{lat:.5f}"}, quote_via=quote)
    return f"{base_url}/#/dashboard?{query}"


def aoi_url(base_url: str, aoi_id: str) -> str:
    return f"{base_url}/#/regioni/{quote(aoi_id, safe='')}"


def opendecision_link(
    settings: Settings, *, istat_code: str, label: str, url: str, kind: ObjectKind = "comune"
) -> str | None:
    """``<OD>/nuova?app=…&kind=…&id=…&label=…&url=…``, se OpenDecision è configurato."""
    od = settings.opendecision.public_url.strip().rstrip("/")
    if not od:
        return None
    query = urlencode(
        {
            "app": settings.opendecision.app_id,
            "kind": kind,
            "id": istat_code,
            "label": label[:200],
            "url": url,
        },
        quote_via=quote,
    )
    return f"{od}/nuova?{query}"


def _hazard(
    hazard: str,
    now_row: Mapping[str, Any],
    forecast: Mapping[str, Any] | None,
    timing: Mapping[str, Any],
    year: int,
    kind: ObjectKind = "comune",
) -> HazardSituation:
    measured = bool(now_row.get("measured", True))
    peak = (
        ForecastPeak(
            level=str(forecast["class"]),
            score=float(forecast["score"]),
            horizon_h=int(forecast["horizon_h"]),
            target_at=datetime.fromisoformat(str(forecast["target_at"])),
        )
        if forecast
        else None
    )
    unmeasured = int(timing.get("forecast_unmeasured_cells") or 0)
    note_peak, note_empty = _FORECAST_NOTES[kind]
    if peak is not None:
        note = note_peak
    elif unmeasured and kind == "cell":
        # Una cella con la sola riga non misurata non ha un «sotto Moderato»
        # da dire: dirlo sarebbe la quiete che non sappiamo.
        note = FORECAST_NOTE_UNMEASURED_CELL
    else:
        note = note_empty
        if timing.get("forecast_run_at") is None:
            note += " " + FORECAST_NOTE_NO_ROWS
    if unmeasured and not (peak is None and kind == "cell"):
        note += f" {unmeasured} celle previste non misurate: mancava il dato, non è quiete."
    return HazardSituation(
        hazard=hazard,
        label=HAZARD_LABEL_IT.get(hazard, hazard),
        current=CurrentState(
            measured=measured,
            level=str(now_row["class"]) if measured else None,
            score=float(now_row["score"]) if measured else None,
            computed_at=timing.get("computed_at"),
            cells=now_row.get("cells"),
            unmeasured_cells=now_row.get("unmeasured_cells"),
        ),
        forecast_72h=peak,
        forecast_run_at=timing.get("forecast_run_at"),
        forecast_unmeasured_cells=unmeasured,
        forecast_note=note,
        attribution=attribuzione(hazard, year),
    )


def _alert(raw: Mapping[str, Any] | None) -> OfficialAlert | None:
    if not raw:
        return None

    def _day(d: Mapping[str, Any] | None) -> OfficialAlertDay | None:
        if not d:
            return None
        return OfficialAlertDay(valid_on=str(d["valido"]), level=int(d["livello"]))

    emesso = raw["emesso"]
    return OfficialAlert(
        zone=str(raw["zona"]),
        issued_at=emesso if isinstance(emesso, datetime) else datetime.fromisoformat(str(emesso)),
        today=_day(raw.get("oggi")),
        tomorrow=_day(raw.get("domani")),
    )


def _exposure(raw: Mapping[str, Any] | None) -> Exposure | None:
    if not raw:
        return None
    return Exposure(
        residents=raw.get("pop_residenti"),
        residents_landslide_p3p4=raw.get("pop_frana_p3p4"),
        residents_hydraulic_p2=raw.get("pop_idraulica_p2"),
        updated=str(raw["aggiornato"]),
        licence=raw.get("licenza"),
        attribution=raw.get("attribuzione"),
    )


def build_situation(
    comune: Mapping[str, Any],
    timing: Mapping[str, Mapping[str, Any]],
    events: Sequence[Mapping[str, Any]],
    *,
    now: datetime,
    base_url: str,
    events_window_days: int,
    limen_version: str,
    opendecision_url: str | None = None,
) -> Situation:
    """La situazione dal dettaglio del comune: copia, non calcola."""
    istat = str(comune["istat_code"])
    url = comune_url(base_url, istat)
    forecast = comune.get("forecast") or {}
    hazards = [
        _hazard(h, row, forecast.get(h), timing.get(h, {}), now.year)
        for h, row in sorted(comune["hazards"].items())
    ]
    official = _alert(comune.get("allerta_ufficiale"))
    exposure = _exposure(comune.get("esposizione_ispra"))
    sources = [Source(label=LIMEN_SOURCE_LABEL, url=url)]
    if any(h.hazard == HazardType.FLOOD.value for h in hazards):
        sources.append(Source(label=GLOFAS_SOURCE_LABEL, url=GLOFAS_SOURCE_URL))
    if official is not None:
        sources.append(Source(label=official.source_label, url=official.source_url))
    if exposure is not None:
        sources.append(Source(label=exposure.source_label, url=exposure.source_url))
    attributions = [h.attribution for h in hazards if h.attribution]
    if exposure is not None and exposure.attribution:
        attributions.append(exposure.attribution)
    return Situation(
        generated_at=now,
        limen_version=limen_version,
        object=SituationObject(
            id=istat,
            label=str(comune["name"]),
            url=url,
            area=SituationArea(istat_code=istat),
        ),
        aoi_id=str(comune["aoi_id"]),
        attention=comune.get("attention"),
        forecast_attention=comune.get("forecast_attention"),
        hazards=hazards,
        official_alert=official,
        exposure=exposure,
        verified_events=[
            VerifiedEvent(
                slug=str(e["slug"]),
                hazard=str(e["hazard"]),
                outcome=str(e["esito"]),
                event_at=e["evento_at"],
                place=str(e["luogo"]),
                source_urls=list(e["source_urls"]),
            )
            for e in events
        ],
        verified_events_window_days=events_window_days,
        sources=sources,
        attributions=attributions,
        opendecision_url=opendecision_url,
    )


def build_area_situation(
    kind: Literal["cell", "aoi"],
    area: Mapping[str, Any],
    *,
    now: datetime,
    base_url: str,
    limen_version: str,
    opendecision_url: str | None = None,
) -> Situation:
    """La situazione di una cella o di una regione dalle righe di ``situation_repo``.

    Copia, non calcola: classe e punteggio della cella peggiore misurata,
    ``measured`` falso quando nessuna cella aveva il dato.
    """
    object_id = str(area["id"])
    if kind == "cell":
        label = f"Cella {object_id}"
        url = cell_url(base_url, object_id, float(area["lon"]), float(area["lat"]))
        polygon = area.get("polygon") or []
        spazio = SituationArea(polygon=[(float(x), float(y)) for x, y in polygon] or None)
        aoi_id = str(area["aoi_id"])
    else:
        label = str(area["name"])
        url = aoi_url(base_url, object_id)
        spazio = SituationArea(circle=Circle(**area["circle"]))
        aoi_id = object_id
    forecast = area.get("forecast") or {}
    timing = area.get("timing") or {}
    hazards = []
    for h, row in sorted(area["hazards"].items()):
        # Una cella è una cella: il conteggio delle celle vale per la regione.
        if kind == "cell":
            row = {k: v for k, v in row.items() if k not in ("cells", "unmeasured_cells")}
        hazards.append(_hazard(h, row, forecast.get(h), timing.get(h, {}), now.year, kind))
    sources = [Source(label=LIMEN_SOURCE_LABELS[kind], url=url)]
    if any(h.hazard == HazardType.FLOOD.value for h in hazards):
        sources.append(Source(label=GLOFAS_SOURCE_LABEL, url=GLOFAS_SOURCE_URL))
    return Situation(
        generated_at=now,
        limen_version=limen_version,
        object=SituationObject(kind=kind, id=object_id, label=label, url=url, area=spazio),
        aoi_id=aoi_id,
        attention=None,
        forecast_attention=None,
        hazards=hazards,
        official_alert=None,
        exposure=None,
        verified_events=None,
        verified_events_window_days=None,
        sources=sources,
        attributions=[h.attribution for h in hazards if h.attribution],
        opendecision_url=opendecision_url,
    )


async def load_area_situation(
    kind: Literal["cell", "aoi"],
    object_id: str,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> Situation | None:
    """La situazione di una cella o di una regione dai repo; ``None`` se non c'è."""
    from limen import __version__
    from limen.data.repos import situation_repo

    settings = settings or get_settings()
    now = now or datetime.now(UTC)
    if kind == "cell":
        area = await situation_repo.cell_situation(object_id)
    else:
        area = await situation_repo.aoi_situation(object_id)
    if area is None:
        return None
    base = public_base_url(settings)
    situation = build_area_situation(kind, area, now=now, base_url=base, limen_version=__version__)
    situation.opendecision_url = opendecision_link(
        settings,
        istat_code=object_id,
        label=situation.object.label,
        url=situation.object.url,
        kind=kind,
    )
    return situation


def aoi_cache_key(aoi_id: str, latest_computed_at: datetime, limen_version: str) -> str:
    """La chiave porta l'ora dell'ultimo calcolo: uno sweep nuovo cambia chiave,
    e la versione, così un deploy non serve il documento della forma vecchia."""
    return f"{AOI_CACHE_KEY}:{limen_version}:{aoi_id}:{latest_computed_at.isoformat()}"


async def cached_aoi_situation(
    cache: DistributedCache | None, aoi_id: str, *, settings: Settings | None = None
) -> Situation | None:
    """La situazione di una regione da ``app_cache``, o calcolata e salvata.

    La lettura di una regione grande scandisce decine di migliaia di celle
    (3-5 s misurati su Puglia e Sicilia). Uno sweep più recente cambia chiave
    e invalida subito; la previsione (4 corse al giorno) e il «picco nelle
    prossime 72 ore» invecchiano al più di :data:`AOI_CACHE_TTL_SECONDS`.
    La cache è un acceleratore, non una fonte: se non risponde (in lettura,
    in scrittura o sull'ora dello sweep) la situazione si calcola e basta.
    """
    from limen import __version__
    from limen.data.repos import situation_repo

    if cache is None:
        return await load_area_situation("aoi", aoi_id, settings=settings)
    key: str | None = None
    try:
        computed_at = await situation_repo.latest_computed_at()
        if computed_at is not None:
            key = aoi_cache_key(aoi_id, computed_at, __version__)
            hit = await cache.get_json(key)
            if isinstance(hit, dict):
                return Situation.model_validate(hit)
    except Exception as exc:
        log.warning("integration.degraded", label="situation.aoi.cache_read", error=str(exc))
        key = None
    situation = await load_area_situation("aoi", aoi_id, settings=settings)
    if situation is not None and key is not None:
        try:
            await cache.set_json(
                key, situation.model_dump(mode="json"), ttl_seconds=AOI_CACHE_TTL_SECONDS
            )
        except Exception as exc:
            log.warning("integration.degraded", label="situation.aoi.cache_write", error=str(exc))
    return situation


async def load_object_situation(
    kind: str,
    object_id: str,
    *,
    settings: Settings | None = None,
    cache: DistributedCache | None = None,
) -> Situation | None:
    """La situazione di un oggetto del protocollo; ``None`` se tipo o id non sono di Limen."""
    pattern = ID_PATTERNS.get(kind)
    if pattern is None or re.fullmatch(pattern, object_id) is None:
        return None
    if kind == "comune":
        return await load_situation(object_id, settings=settings)
    if kind == "aoi":
        return await cached_aoi_situation(cache, object_id, settings=settings)
    return await load_area_situation("cell", object_id, settings=settings)


async def load_situation(
    istat_code: str, *, settings: Settings | None = None, now: datetime | None = None
) -> Situation | None:
    """La situazione di un comune dai repo; ``None`` se il comune non c'è."""
    from limen import __version__
    from limen.data.repos import comune_risk, verifiche_eventi_repo

    settings = settings or get_settings()
    now = now or datetime.now(UTC)
    detail = await comune_risk.comune_detail(istat_code)
    if detail is None:
        return None
    comune = detail["comune"]
    window = settings.opendecision.events_window_days
    timing = await comune_risk.comune_timing(istat_code)
    events = await verifiche_eventi_repo.per_comune(
        istat_code, dal=now - timedelta(days=window), al=now
    )
    base = public_base_url(settings)
    return build_situation(
        comune,
        timing,
        events,
        now=now,
        base_url=base,
        events_window_days=window,
        limen_version=__version__,
        opendecision_url=opendecision_link(
            settings,
            istat_code=istat_code,
            label=str(comune["name"]),
            url=comune_url(base, istat_code),
        ),
    )


__all__ = [
    "AOI_CACHE_KEY",
    "AOI_CACHE_TTL_SECONDS",
    "AVVERTENZA",
    "DISCLAIMER",
    "FORMAT",
    "VERSION",
    "Situation",
    "aoi_cache_key",
    "build_area_situation",
    "build_situation",
    "cached_aoi_situation",
    "load_area_situation",
    "load_object_situation",
    "load_situation",
    "situation_schema",
]
