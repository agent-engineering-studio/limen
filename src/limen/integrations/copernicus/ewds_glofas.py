"""GloFAS dall'EWDS: la portata ordinaria dei nodi (#200) e la previsione.

Il riempimento notturno (`openmeteo/glofas_riferimenti.py`) chiede due anni di
portata nodo per nodo all'API pubblica di Open-Meteo: ~52 chiamate a nodo,
3.366 nodi, un tetto di 10.000 al giorno — tre settimane. Lo stesso dato sta
nell'Early Warning Data Store di Copernicus (`cems-glofas-historical`), che lo
serve a griglia: due anni sull'Italia sono 25 richieste mensili, e la quota di
Open-Meteo resta allo sweep.

Richieste, download, scelta della cella e lettura dei NetCDF vengono dal
pacchetto `glofas-ewds` (Apache-2.0, estratto da qui): GloFAS 4 e non 5, la
cella che Open-Meteo serve (quella dichiarata spostata di un passo a est,
28 nodi su 28 l'11 ottobre 2026), consolidato e poi «intermediate», la corsa di
controllo, il ``valid_time`` che è la fine del giorno. Qui resta ciò che è di
Limen: le credenziali dalle impostazioni, l'etichetta ``fonte`` delle righe,
la regola dei giorni minimi del riempimento da Open-Meteo e i log.

Il download è una dipendenza facoltativa (gruppo `copernicus`) e la licenza
CEMS-Floods va accettata una volta sul sito. Nel percorso orario non entra
niente: lo sweep legge le tabelle.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from glofas_ewds import (
    FORECAST_DATASET,
    GLOFAS_VERSION,
    HISTORY_LATENCY_DAYS,
    REFORECAST_DATASET,
    Node,
    Retriever,
    cdsapi_client,
    discharge_series,
    download_forecast,
    download_history,
    ensemble_members,
    forecast_peaks,
    peak_day,
    references,
)

from limen.core.logging import get_logger
from limen.integrations._http import fetch_with_retry
from limen.integrations.openmeteo.flood import MIN_REFERENCE_DAYS

log = get_logger(__name__)

#: L'etichetta delle righe di `glofas_riferimento` scritte da qui.
FONTE = f"ewds:{GLOFAS_VERSION}"
#: Quanti giorni indietro arriva lo storico dell'EWDS (intermediate compreso).
LATENZA_STORICO_GIORNI = HISTORY_LATENCY_DAYS

Nodo = Node


class _ConLog:
    """Un ``Retriever`` che scrive nel log ogni richiesta prima di inoltrarla.

    Il pacchetto non logga; così ogni file chiesto alla coda dell'EWDS, e il
    ripiego su «intermediate» di un mese senza consolidato, resta visibile.
    """

    def __init__(self, client: Retriever) -> None:
        self._client = client

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> Any:
        prodotto = request.get("dataset_type") or request.get("product_type")
        log.info(
            "ewds.scarica",
            dataset=name,
            file=Path(target).name,
            prodotto=prodotto[0] if isinstance(prodotto, list) else prodotto,
            giorni=len(request.get("day", [])),
        )
        return self._client.retrieve(name, request, target)


def nuovo_client(url: str, key: str) -> Retriever:
    """Un client EWDS con le credenziali delle impostazioni, non dell'ambiente."""
    return _ConLog(cdsapi_client(url, key))


@dataclass(frozen=True, slots=True)
class FormaRichiesta:
    """Come si adatta una richiesta della libreria alla forma che l'EWDS accetta.

    Il solo posto dove cambia la forma delle richieste delle misure del
    laboratorio (#808): dal 10/12/2026 GloFAS v5 rinomina le variabili del
    dataset della previsione e aggiunge l'opzione «Timespan». ``v4`` lascia la
    richiesta com'è (quella della produzione); ``v5`` è la forma annunciata,
    da confermare con `limen glofas-canary` (``LIMEN_GLOFAS_CANARY_FORM=v5``).
    """

    nome: str
    #: I dataset a cui si applica; gli altri passano com'erano.
    dataset: tuple[str, ...] = ()
    rinomina_variabili: Mapping[str, str] = field(default_factory=dict)
    aggiungi: Mapping[str, Any] = field(default_factory=dict)

    def adatta(self, dataset: str, richiesta: dict[str, Any]) -> dict[str, Any]:
        if dataset not in self.dataset:
            return richiesta
        out = dict(richiesta)
        if "variable" in out:
            out["variable"] = [self.rinomina_variabili.get(v, v) for v in out["variable"]]
        return {**out, **self.aggiungi}


FORME: dict[str, FormaRichiesta] = {
    "v4": FormaRichiesta("v4"),
    "v5": FormaRichiesta(
        "v5",
        dataset=(FORECAST_DATASET,),
        rinomina_variabili={
            "river_discharge_in_the_last_24_hours": "average_river_discharge_in_the_last_24_hours"
        },
        aggiungi={"timespan": ["time_mean"]},
    ),
}


class _ConForma:
    """Un ``Retriever`` che adatta ogni richiesta alla forma prima di inoltrarla."""

    def __init__(self, client: Retriever, forma: FormaRichiesta) -> None:
        self._client = client
        self._forma = forma

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> Any:
        return self._client.retrieve(name, self._forma.adatta(name, request), target)


def con_forma(client: Retriever, forma: FormaRichiesta) -> Retriever:
    return (
        client if not forma.aggiungi and not forma.rinomina_variabili else _ConForma(client, forma)
    )


#: Ciò che l'EWDS risponde quando la coda delle richieste dell'account è piena
#: (8/12/2026: «Maximum number of queued requests», e la previsione di
#: produzione rifiutata). L'account è condiviso con la produzione: chi la
#: incontra smette di chiedere, non riprova.
_CODA_PIENA = re.compile(r"queued requests|too many (queued )?requests|\b429\b", re.IGNORECASE)
#: Errori che non dicono niente sulla forma della richiesta.
_TRANSITORIO = re.compile(r"\b50[234]\b|timed? ?out|connection|temporar|unavailable", re.IGNORECASE)


def coda_piena(exc: BaseException) -> bool:
    return bool(_CODA_PIENA.search(str(exc)))


def transitorio(exc: BaseException) -> bool:
    """Coda piena, rete o servizio giù: un errore che non dice se la forma è cambiata."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return coda_piena(exc) or bool(_TRANSITORIO.search(str(exc)))


_VINCOLI = "{url}/retrieve/v1/processes/{dataset}/constraints"


async def giorni_offerti(url: str, mese: int) -> list[str]:
    """I giorni (``hday``) che l'EWDS offre per ``mese`` nelle ri-previsioni GloFAS 4.

    I vincoli pubblici del dataset: niente chiave, niente coda.
    """
    corpo = {
        "inputs": {
            "system_version": [GLOFAS_VERSION],
            "hydrological_model": ["lisflood"],
            "hmonth": [f"{mese:02d}"],
        }
    }
    risposta = await fetch_with_retry(
        "POST",
        _VINCOLI.format(url=url.rstrip("/"), dataset=REFORECAST_DATASET),
        json=corpo,
    )
    risposta.raise_for_status()
    giorni: list[str] = risposta.json()["hday"]
    return giorni


def scarica(cartella: Path, inizio: date, fine: date, *, client: Retriever) -> list[Path]:
    """Un NetCDF per mese in ``cartella``; un mese già scaricato non si richiede."""
    return download_history(cartella, inizio, fine, client=client)


def serie_per_nodo(
    files: Iterable[Path], nodi: list[Nodo], *, inizio: date, fine: date
) -> dict[Nodo, list[float]]:
    """La portata giornaliera della cella Open-Meteo di ogni nodo; il mascherato non entra."""
    return discharge_series(files, nodi, start=inizio, end=fine)


def riferimenti(serie: dict[Nodo, list[float]], *, percentile: float) -> dict[Nodo, float | None]:
    """Il percentile di ogni serie; ``None`` sotto ``MIN_REFERENCE_DAYS``,
    con la stessa regola del riempimento da Open-Meteo."""
    return references(serie, p=percentile, min_days=MIN_REFERENCE_DAYS)


def scarica_previsione(cartella: Path, corsa: date, *, client: Retriever) -> Path:
    """Il file della corsa ``corsa`` in ``cartella``; se c'è già, non si richiede."""
    return download_forecast(cartella, corsa, client=client)


def picchi_per_nodo(path: Path, nodi: list[Nodo]) -> dict[Nodo, float]:
    """Il massimo previsto nella cella di ogni nodo; fuori o mascherato non compare."""
    return forecast_peaks(path, nodi)


#: Il giorno del massimo di una serie ``(membro, anticipo)`` della corsa:
#: ``glofas_ewds.peak_day``. Verificato il 10 novembre 2026 sul Serchio.
giorno_del_picco = peak_day


def giorni_dei_picchi(path: Path, nodi: list[Nodo], corsa: date) -> dict[Nodo, date | None]:
    """Il giorno del picco di ogni nodo che ha una previsione."""
    return {n: giorno_del_picco(v, corsa) for n, v in ensemble_members(path, nodi).items()}


__all__ = [
    "FONTE",
    "FORME",
    "LATENZA_STORICO_GIORNI",
    "FormaRichiesta",
    "Nodo",
    "coda_piena",
    "con_forma",
    "giorni_dei_picchi",
    "giorni_offerti",
    "giorno_del_picco",
    "nuovo_client",
    "picchi_per_nodo",
    "riferimenti",
    "scarica",
    "scarica_previsione",
    "serie_per_nodo",
    "transitorio",
]
