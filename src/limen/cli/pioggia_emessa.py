"""La pioggia come fu prevista, per il backtest delle frane (#345, C9).

Il backtest delle frane misura il motore sulla pioggia della rianalisi: è un
nowcast con la pioggia perfetta, e il carico che ne esce (9,7 % dei
comuni-giorno con la v1.1) non è quello che l'esercizio paga con la pioggia
prevista (39,6 % a +24 h il 4/12/2026). Qui la pioggia di ogni ora viene
dall'archivio delle previsioni **emesse** di Open-Meteo, con l'anticipo
scelto, come già fa il backtest delle alluvioni in modalità ``issued``.

``precipitation_previous_dayN`` dà, per un'ora, la previsione emessa N giorni
prima. L'innesco della v1.1 è la cumulata delle 24 ore prima dell'istante
valutato: per una previsione a +L ore quelle 24 ore hanno anticipo fra L-24 e
L, cioè la variabile del giorno L/24 - 1 (``precipitation`` per +24 h,
``_previous_day1`` per +48 h, ``_previous_day2`` per +72 h). Le ore prima
della finestra restano della rianalisi: gli antecedenti, in esercizio, sono
osservati. Approssimazione da dichiarare: anche le ore più vecchie di 24 h
dentro la finestra prendono la stessa variabile, che conta solo per le
durate lunghe (spente nella v1.1, #733).

I nodi vanno sulla griglia nativa di ECMWF IFS (0,25°): a 0,1° si
chiederebbero più volte gli stessi punti, e l'archivio è sulla quota pubblica
condivisa con GloFAS. La risposta si salva su disco: le tre varianti di
anticipo leggono la stessa richiesta.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from limen.cli.backtest_flood import ISSUED_ARCHIVE_START
from limen.core.logging import get_logger

log = get_logger(__name__)

#: Anticipo in ore → la variabile dell'archivio che lo porta.
VARIABILE_PER_ANTICIPO: dict[int, str] = {
    24: "precipitation",
    48: "precipitation_previous_day1",
    72: "precipitation_previous_day2",
}

#: Il passo della griglia nativa di ECMWF IFS 0.25°.
PASSO_IFS = 0.25

#: Quante ore della finestra possono mancare all'archivio prima che la misura
#: smetta di essere sulla pioggia emessa: le ore mancanti restano della
#: rianalisi, e oltre questa quota il report direbbe «emessa» misurando ERA5.
QUOTA_MANCANTI_MAX = 0.05


class PioggiaEmessaError(Exception):
    """La pioggia emessa non c'è abbastanza per misurare."""


def nodi_ifs(
    nodes: list[tuple[float, float]], passo: float = PASSO_IFS
) -> tuple[list[tuple[float, float]], list[int]]:
    """I nodi agganciati alla griglia del modello, senza doppioni, e per ogni
    nodo di partenza l'indice del suo nodo agganciato."""
    unici: dict[tuple[float, float], int] = {}
    indice: list[int] = []
    for lon, lat in nodes:
        chiave = (round(round(lon / passo) * passo, 4), round(round(lat / passo) * passo, 4))
        indice.append(unici.setdefault(chiave, len(unici)))
    return list(unici), indice


def _cartella_cache(base: Path, inizio: datetime, fine: datetime, modello: str) -> Path:
    testo = json.dumps([inizio.isoformat(), fine.isoformat(), modello])
    return base / hashlib.sha256(testo.encode()).hexdigest()[:16]


def _file_nodo(cartella: Path, nodo: tuple[float, float]) -> Path:
    return cartella / f"{nodo[0]:.4f}_{nodo[1]:.4f}.json"


async def _scarica(
    nodi: list[tuple[float, float]], inizio: datetime, fine: datetime, modello: str
) -> list[dict[str, Any]]:
    from limen.integrations.openmeteo.client import historical_forecast_url
    from limen.integrations.openmeteo.flood import OpenMeteoFloodClient

    return await OpenMeteoFloodClient().fetch_grid(
        historical_forecast_url(),
        nodi,
        {
            "hourly": ",".join(VARIABILE_PER_ANTICIPO.values()),
            "start_date": inizio.date().isoformat(),
            "end_date": fine.date().isoformat(),
            "models": modello,
            "timezone": "UTC",
        },
        "backtest.pioggia_emessa",
    )


async def serie_emesse(
    nodi: list[tuple[float, float]],
    inizio: datetime,
    fine: datetime,
    *,
    modello: str,
    cartella: Path,
) -> list[dict[str, Any]]:
    """La risposta dell'archivio per ogni nodo, dalla cache se c'è.

    La cache è per nodo: un 429 a metà richiesta lascia salvati i nodi già
    arrivati, e la corsa dopo chiede solo quelli che mancano. Salvare solo le
    risposte complete buttava via, per quattro nodi respinti, i cento già
    pagati sulla quota pubblica (5/12/2026).
    """
    dove = _cartella_cache(cartella, inizio, fine, modello)
    dove.mkdir(parents=True, exist_ok=True)
    trovati: dict[tuple[float, float], dict[str, Any]] = {}
    for nodo in nodi:
        file = _file_nodo(dove, nodo)
        if file.exists():
            trovati[nodo] = json.loads(file.read_text(encoding="utf-8"))
    mancanti = [n for n in nodi if n not in trovati]
    log.info("backtest.pioggia_emessa.cache", nodi=len(nodi), da_scaricare=len(mancanti))
    if mancanti:
        for nodo, punto in zip(
            mancanti, await _scarica(mancanti, inizio, fine, modello), strict=False
        ):
            if punto.get("hourly"):
                _file_nodo(dove, nodo).write_text(json.dumps(punto), encoding="utf-8")
                trovati[nodo] = punto
    return [trovati.get(n, {}) for n in nodi]


def pioggia_per_ora(
    risposta: list[dict[str, Any]],
    indice: list[int],
    *,
    anticipo: int,
    inizio: datetime,
    fine: datetime,
) -> dict[datetime, list[float | None]]:
    """Ora → pioggia emessa di ogni nodo di partenza, nel formato che
    ``pioggia_dal_radar`` sostituisce alla rianalisi.

    Solleva :class:`PioggiaEmessaError` se mancano più ore della quota
    ammessa: un'ora senza previsione resterebbe della rianalisi.
    """
    variabile = VARIABILE_PER_ANTICIPO[anticipo]
    per_nodo: list[dict[datetime, float]] = []
    for punto in risposta:
        orario = punto.get("hourly") or {}
        valori: dict[datetime, float] = {}
        for t, v in zip(orario.get("time") or [], orario.get(variabile) or [], strict=False):
            if v is None or (isinstance(v, float) and math.isnan(v)):
                continue
            ora = datetime.fromisoformat(t).replace(tzinfo=UTC)
            if inizio <= ora <= fine:
                valori[ora] = float(v)
        per_nodo.append(valori)

    ore: list[datetime] = []
    t = inizio
    while t <= fine:
        ore.append(t)
        t += timedelta(hours=1)
    usati = set(indice)
    mancanti = sum(1 for ora in ore for k in usati if k >= len(per_nodo) or ora not in per_nodo[k])
    totale = len(ore) * len(usati)
    if totale == 0 or mancanti / totale > QUOTA_MANCANTI_MAX:
        raise PioggiaEmessaError(
            f"pioggia emessa a +{anticipo} h mancante su {mancanti} ore-nodo di {totale}"
        )
    return {
        ora: [per_nodo[k].get(ora) if k < len(per_nodo) else None for k in indice] for ora in ore
    }


def controlla_finestra(inizio: datetime) -> None:
    """L'archivio parte dal 1° febbraio 2024; l'innesco guarda 24 ore prima."""
    if (inizio - timedelta(days=1)).date() < ISSUED_ARCHIVE_START:
        raise PioggiaEmessaError(
            f"l'archivio delle previsioni emesse parte dal {ISSUED_ARCHIVE_START}: "
            "la finestra deve cominciare almeno un giorno dopo"
        )
