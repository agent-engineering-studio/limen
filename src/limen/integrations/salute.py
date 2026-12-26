"""Come stanno le fonti esterne: l'ultimo successo e l'ultimo errore (#408).

Il 3 novembre 2026 Open-Meteo pubblico ha risposto 429 per ore e l'incendio è
stato «non misurato» su tutta l'Italia: lo dicevano solo i log del worker. Ogni
chiamata passa da :func:`limen.integrations._http.fetch_with_retry`, che qui
annota l'esito per fonte, riconosciuta dall'host; il battito del worker
riversa il registro in ``salute_fonti`` (migrazione 088) e la pagina «Salute»
lo legge.

Il registro è del processo e si svuota a ogni riversamento: costa un dizionario
per chiamata, nessuna scrittura sul database nel percorso della richiesta. Un
4xx che non è un 429 non è un guasto della fonte (un fotogramma radar scaduto
risponde 404 per costruzione) e non si annota.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from urllib.parse import urlsplit

from limen.core.models.hazard import HazardType


@dataclass(frozen=True, slots=True)
class Feed:
    """Una componente di un pericolo che la fonte alimenta (#842)."""

    hazard: HazardType
    #: Il nome della componente nel breakdown del pericolo: le lettere della
    #: frana (``M``, ``H``, …), ``pluvial``/``fluvial``/``susceptibility``
    #: per l'alluvione, ``fwi`` per l'incendio; ``validation`` è la verifica
    #: a posteriori, che non entra nel punteggio.
    component: str
    #: Senza questa fonte il segnale grezzo che decide ``measured()`` può
    #: mancare: è una causa possibile delle celle «non misurate». Una fonte
    #: che muove soltanto un termine additivo (il sisma E, il post-incendio F)
    #: abbassa l'affidabilità ma non lascia la cella non misurata.
    decides_measured: bool = False


@dataclass(frozen=True, slots=True)
class Fonte:
    id: str
    nome: str
    pericoli: tuple[HazardType, ...]
    #: Una fonte di dati statici (scaricati una volta, all'ingest) non lascia
    #: celle «non misurate» quando è giù: non è fra le loro cause.
    statica: bool = False
    feeds: tuple[Feed, ...] = ()


_TUTTI = (HazardType.LANDSLIDE, HazardType.FLOOD, HazardType.WILDFIRE)
_L, _F, _W = HazardType.LANDSLIDE, HazardType.FLOOD, HazardType.WILDFIRE

#: Open-Meteo, locale o pubblico, porta la pioggia della frana (M) e il suo
#: uplift idraulico (H), la pioggia dell'alluvione e il meteo della catena FWI.
_METEO = (
    Feed(_L, "M", decides_measured=True),
    Feed(_L, "H"),
    Feed(_F, "pluvial", decides_measured=True),
    Feed(_W, "fwi", decides_measured=True),
)

#: Le fonti che la pagina conosce. Una chiamata a un host che non è qui non si
#: annota: la pagina dice dei dati che muovono la mappa, non di ogni URL.
FONTI: dict[str, Fonte] = {
    f.id: f
    for f in (
        Fonte("openmeteo_locale", "Open-Meteo locale (meteo e previsioni)", _TUTTI, feeds=_METEO),
        Fonte("openmeteo", "Open-Meteo pubblico", _TUTTI, feeds=_METEO),
        Fonte(
            "glofas",
            "GloFAS via Open-Meteo (portata dei fiumi)",
            (HazardType.FLOOD,),
            feeds=(Feed(_F, "fluvial", decides_measured=True), Feed(_L, "H")),
        ),
        Fonte(
            "dpc",
            "Radar DPC (pioggia osservata)",
            (HazardType.FLOOD, HazardType.WILDFIRE),
            feeds=(
                Feed(_F, "pluvial", decides_measured=True),
                Feed(_W, "fwi", decides_measured=True),
            ),
        ),
        Fonte(
            "effis",
            "EFFIS (incendi e FWI europeo)",
            (HazardType.WILDFIRE,),
            feeds=(Feed(_L, "F"), Feed(_W, "validation")),
        ),
        Fonte(
            "firms",
            "NASA FIRMS (fuochi attivi)",
            (HazardType.WILDFIRE,),
            feeds=(Feed(_L, "F"), Feed(_W, "validation")),
        ),
        Fonte("ingv", "INGV (terremoti)", (HazardType.LANDSLIDE,), feeds=(Feed(_L, "E"),)),
        Fonte(
            "eea",
            "EEA Copernicus Land (impermeabilizzazione, acqua e umido)",
            (HazardType.FLOOD,),
            statica=True,
            feeds=(Feed(_F, "susceptibility"),),
        ),
    )
}


@dataclass(slots=True)
class Esito:
    ultimo_ok: datetime | None = None
    ultimo_errore: datetime | None = None
    errore: str | None = None
    #: Lo stato HTTP dell'ultimo errore; ``None`` se la fonte non ha risposto.
    stato_http: int | None = None


_REGISTRO: dict[str, Esito] = {}


@cache
def _host_open_meteo_locali() -> frozenset[str]:
    # Dal profilo risolto: con ``OPENMETEO__PROFILE=autonomous`` gli URL singoli sono vuoti.
    from limen.integrations.openmeteo.profile import INSTANCE_PATHS, current, is_public_url

    urls = current().urls
    return frozenset(
        h
        for e in INSTANCE_PATHS
        if not is_public_url(urls[e]) and (h := urlsplit(urls[e]).hostname)
    )


def fonte_di(url: str) -> str | None:
    parti = urlsplit(url)
    host = (parti.hostname or "").lower()
    if host.startswith("flood-api.") and host.endswith("open-meteo.com"):
        return "glofas"
    # GloFAS dall'istanza propria (#858) resta GloFAS: la pagina dice la portata
    # dei fiumi, non l'host che la serve.
    if host in _host_open_meteo_locali() and parti.path.rstrip("/").endswith("/v1/flood"):
        return "glofas"
    if host in _host_open_meteo_locali():
        return "openmeteo_locale"
    if host.endswith("open-meteo.com"):
        return "openmeteo"
    if host.endswith("protezionecivile.gov.it") or host.endswith("protezionecivile.it"):
        return "dpc"
    if "effis" in host:
        return "effis"
    if "firms" in host or host.endswith("earthdata.nasa.gov"):
        return "firms"
    if host.endswith("ingv.it"):
        return "ingv"
    if host.endswith("discomap.eea.europa.eu"):
        return "eea"
    return None


def messaggio(*, stato_http: int | None = None, eccezione: BaseException | None = None) -> str:
    """L'errore in italiano, per chi guarda la pagina: il dettaglio resta nei log."""
    if stato_http == 429:
        return "Quota esaurita (429): la fonte rifiuta altre richieste per ora."
    if stato_http is not None:
        return f"La fonte risponde con un errore del server ({stato_http})."
    if eccezione is not None:
        return f"Fonte non raggiungibile ({type(eccezione).__name__})."
    return "Errore sconosciuto."


def annota(
    url: str,
    *,
    errore: str | None = None,
    stato_http: int | None = None,
    quando: datetime | None = None,
) -> None:
    fonte = fonte_di(url)
    if fonte is None:
        return
    adesso = quando or datetime.now(UTC)
    esito = _REGISTRO.setdefault(fonte, Esito())
    if errore is None:
        esito.ultimo_ok = adesso
    else:
        esito.ultimo_errore = adesso
        esito.errore = errore
        esito.stato_http = stato_http


def svuota() -> dict[str, Esito]:
    """Il registro accumulato dall'ultimo riversamento, e un registro vuoto."""
    fuori = dict(_REGISTRO)
    _REGISTRO.clear()
    return fuori
