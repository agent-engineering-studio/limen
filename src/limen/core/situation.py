"""La situazione di un comune: il contratto in sola lettura per OpenDecision (#768).

Un documento versionato (``limen.situation`` 1.0) che dice, per ogni pericolo
abilitato, la classe di adesso e il picco previsto nelle 72 ore, se il dato
mancava («non misurato» non è «nessun pericolo»), l'allerta ufficiale DPC
della zona, l'esposizione ISPRA, gli eventi verificati nel comune, da dove
viene ogni numero e l'avvertenza che non è un'allerta.

**Nessun numero nuovo.** Il costruttore è puro e copia ciò che i repo già
restituiscono alla mappa (``comune_detail``, ``comune_timing``, il registro
delle verifiche): una classe non misurata esce ``None``, mai con il suo
punteggio, e un pericolo senza righe previsionali esce senza picco, con la
nota che lo stato previsionale tiene solo le celle da Moderato in su.

Lo schema JSON del contratto è ``docs/contracts/situation-1.0.schema.json``,
generato da :class:`Situation`: un test lo confronta, così un cambio della
forma è sempre una scelta (e un cambio di versione), mai un effetto
collaterale.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ConfigDict, Field

from limen.config.settings import Settings, get_settings
from limen.core.eventi import AVVERTENZA, attribuzione
from limen.core.models.hazard import HazardType

FORMAT: Literal["limen.situation"] = "limen.situation"
VERSION: Literal["1.0"] = "1.0"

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

DPC_SOURCE_LABEL = "Dipartimento della Protezione Civile — bollettino di criticità"
DPC_SOURCE_URL = "https://github.com/pcm-dpc/DPC-Bollettini-Criticita-Idrogeologica-Idraulica"
ISPRA_SOURCE_LABEL = "ISPRA IdroGEO — indicatori di rischio del comune"
ISPRA_SOURCE_URL = "https://idrogeo.isprambiente.it"
GLOFAS_SOURCE_LABEL = "Copernicus Emergency Management Service — GloFAS"
GLOFAS_SOURCE_URL = "https://global-flood.emergency.copernicus.eu"
LIMEN_SOURCE_LABEL = "Limen — stima di pericolo per il comune"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SituationObject(_Model):
    """L'oggetto, con ``kind`` e ``id`` come nel protocollo di OpenDecision."""

    kind: Literal["comune"] = "comune"
    id: str = Field(pattern=r"^\d{6}$", description="Codice ISTAT del comune.")
    label: str
    url: str = Field(description="La pagina pubblica del comune su Limen.")


class CurrentState(_Model):
    measured: bool = Field(
        description="Falso quando mancava un dato in ingresso: non vuol dire nessun pericolo."
    )
    level: str | None = Field(
        description="RiskLevel della cella peggiore; null se non misurato.",
    )
    score: float | None = Field(description="Punteggio della cella peggiore; null se non misurato.")
    computed_at: datetime | None = None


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
    version: Literal["1.0"] = VERSION
    generated_at: datetime
    limen_version: str
    object: SituationObject
    aoi_id: str
    attention: float | None = Field(
        description="L'indice di attenzione sui pericoli misurati; null se nessuno lo è."
    )
    forecast_attention: float | None = None
    hazards: list[HazardSituation]
    official_alert: OfficialAlert | None = None
    exposure: Exposure | None = None
    verified_events: list[VerifiedEvent]
    verified_events_window_days: int
    sources: list[Source]
    attributions: list[str]
    disclaimer: str = DISCLAIMER
    opendecision_url: str | None = Field(
        default=None,
        description="Apre in OpenDecision una decisione su questo comune (solo un link: "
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


def opendecision_link(settings: Settings, *, istat_code: str, label: str, url: str) -> str | None:
    """``<OD>/nuova?app=…&kind=comune&id=…&label=…&url=…``, se OpenDecision è configurato."""
    od = settings.opendecision.public_url.strip().rstrip("/")
    if not od:
        return None
    query = urlencode(
        {
            "app": settings.opendecision.app_id,
            "kind": "comune",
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
    if peak is not None:
        note = "Il picco fra +24, +48 e +72 h sulle celle del comune."
    else:
        note = FORECAST_NOTE_EMPTY
    if unmeasured:
        note += f" {unmeasured} celle previste non misurate: mancava il dato, non è quiete."
    return HazardSituation(
        hazard=hazard,
        label=HAZARD_LABEL_IT.get(hazard, hazard),
        current=CurrentState(
            measured=measured,
            level=str(now_row["class"]) if measured else None,
            score=float(now_row["score"]) if measured else None,
            computed_at=timing.get("computed_at"),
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
        object=SituationObject(id=istat, label=str(comune["name"]), url=url),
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
    "AVVERTENZA",
    "DISCLAIMER",
    "FORMAT",
    "VERSION",
    "Situation",
    "build_situation",
    "load_situation",
    "situation_schema",
]
