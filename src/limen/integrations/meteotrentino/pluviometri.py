"""Pioggia oraria misurata dai pluviometri di Meteotrentino, per nodo.

La stessa domanda dei pluviometri ARPA Lombardia (#505), sul Trentino: quanto
del mancato è della pioggia del modello e quanto del motore. Archivio aperto
della Provincia autonoma di Trento (CC BY 4.0, «Provincia Autonoma di Trento -
Meteotrentino»): l'anagrafica in ``catalog/stations.json`` e, per ogni mese, un
Parquet con tutte le stazioni e le variabili (``station, code, time, value,
quality``), elencato in ``bulk/manifest.json``. I Parquet si leggono con
``pyarrow``: gruppo uv ``pluviometri``.

Il file di dicembre porta anche il pomeriggio del 31 dicembre dell'anno prima,
che sta già nel dicembre precedente (``2026-12`` ripete 3.580 righe di
``2025-12``): da ogni file si tengono solo le righe del suo mese, o lo stesso
istante si conterebbe due volte.

La pioggia (codice ``10.00``) è il totale dei cinque minuti che finiscono
all'istante indicato. I timestamp del Parquet sono assoluti; l'ora solare
(UTC+1) serve a dire a che giorno e a che mese appartiene una misura.

Contano i codici di qualità validi (1-3) e il 145, il teletrasmesso non ancora
validato: la validazione arriva con più di un anno di ritardo (a novembre 2026
ottobre 2025 era al 79 % di 145), e senza il 145 un backtest recente non
avrebbe pioggia. Il log dice quante misure lo sono. Restano fuori i dati dubbi
(140), la neve (85, 90) e le serie ricostruite con l'intelligenza artificiale,
che sono stime e non misure.

Un'ora è misurata se ha tutte le sue dodici misure **e** il suo giorno ne ha
almeno ``_COPERTURA_MINIMA``; altrimenti è ``None`` e resta sul modello. L'ora
da sola non basta: prima del 2009 l'archivio salvava solo gli intervalli
piovosi, e un'ora di pioggia continua sembrerebbe completa in un giorno di
buchi. Il giorno da solo nemmeno: le righe che mancano (un picco marcato
dubbio, una trasmissione caduta) cadono proprio nelle ore di temporale, che
varrebbero zero.

Ogni file si riduce subito a somme e conteggi per stazione e ora: le righe a
cinque minuti di anni di backtest non stanno in memoria.

La lettura e le regole sono di ``regional-raingauges`` (``trentino``): qui
restano il client HTTP condiviso di Limen, i nomi italiani e il degrado.

Sola lettura: una sorgente che non risponde restituisce ``{}`` e logga
``integration.degraded``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from regional_raingauges import trentino as _rg

from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient, fetch_with_retry
from limen.integrations.arpa_lombardia.pluviometri import Pluviometro, associa, pluviometro

log = get_logger(__name__)

BASE = _rg.BASE
STAZIONI = _rg.REGISTER
MANIFEST = _rg.MANIFEST
#: Precipitazione, totale dei cinque minuti.
CODICE = _rg.RAIN_CODE
_CET = _rg.CET


@dataclass(frozen=True, slots=True)
class OraStazione:
    """Le misure accettate di una stazione nell'ora UTC ``(ora-1h, ora]``."""

    stazione: str
    ora: datetime
    misure: int
    mm: float
    teletrasmesse: int


def confini_mese(anno: int, numero: int) -> tuple[datetime, datetime]:
    """Primo istante del mese e del successivo, in ora solare."""
    return _rg.month_bounds(anno, numero)


def file_per(
    manifest: dict[str, Any], start: datetime, end: datetime
) -> list[tuple[str, datetime, datetime]]:
    """``(file, inizio, fine del mese)`` dei mesi che toccano ``(start, end]``."""
    return [(f.path, f.start, f.end) for f in _rg.files_for(manifest, start, end)]


def ore_del_file(
    contenuto: bytes,
    sensori: list[str],
    *,
    da: datetime,
    a: datetime,
) -> list[OraStazione]:
    """Le ore di pioggia accettata di ``sensori`` con istanti in ``[da, a)``."""
    return [
        OraStazione(h.station, h.hour, h.measures, h.mm, h.telemetry)
        for h in _rg.hours_of_file(contenuto, sensori, start=da, end=a)
    ]


def ore_dai_cinque_minuti(
    ore: Iterable[OraStazione],
    *,
    sensori: list[str],
    start: datetime,
    end: datetime,
) -> dict[datetime, list[float | None]]:
    """``regional_raingauges.trentino.hourly_from_five_minutes``."""
    return _rg.hourly_from_five_minutes(
        (_rg.StationHour(o.stazione, o.ora, o.misure, o.mm, o.teletrasmesse) for o in ore),
        ids=sensori,
        start=start,
        end=end,
    )


async def scarica(percorso: str) -> httpx.Response:
    client = await SharedHttpClient.get()
    return await fetch_with_retry("GET", f"{BASE}/{percorso}", client=client)


class _Trentino(_rg.Trentino):
    """La fonte della libreria, con i file letti dal client condiviso di Limen."""

    async def download(self, path: str) -> httpx.Response:
        return await scarica(path)


async def pluviometri(bbox: tuple[float, float, float, float]) -> list[Pluviometro]:
    """Le stazioni con pioggia a cinque minuti dentro ``bbox`` (lon/lat), dismesse comprese."""
    fonte = _Trentino(httpx.AsyncClient())
    try:
        return [pluviometro(s) for s in await fonte.stations(bbox)]
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        log.warning("integration.degraded", source="meteotrentino", error=str(exc))
        return []
    finally:
        await fonte.aclose()


async def oraria(
    nodi: list[tuple[float, float]],
    start: datetime,
    end: datetime,
    *,
    raggio_km: float,
    bbox: tuple[float, float, float, float],
) -> dict[datetime, list[float | None]]:
    """Pioggia di ogni ora ``(h-1, h]`` in ``(start, end]``, per nodo (mm).

    Stessa forma di :func:`limen.integrations.arpa_lombardia.pluviometri.oraria`:
    ``None`` dove il nodo non ha un pluviometro entro ``raggio_km`` o il
    pluviometro in quell'ora non ha misurato.
    """
    attivi = [
        p
        for p in await pluviometri(bbox)
        if (p.dal is None or p.dal <= end.date()) and (p.al is None or p.al >= start.date())
    ]
    scelti = associa(nodi, attivi, raggio_km=raggio_km)
    sensori = sorted({p.idsensore for p in scelti if p is not None})
    if not sensori:
        return {}
    fonte = _Trentino(httpx.AsyncClient())
    try:
        ore = await fonte.station_hours(sensori, start, end)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        log.warning("integration.degraded", source="meteotrentino", error=str(exc))
        return {}
    finally:
        await fonte.aclose()
    per_sensore = _rg.hourly_from_five_minutes(ore, ids=sensori, start=start, end=end)
    indice = {s: k for k, s in enumerate(sensori)}
    misure = sum(o.measures for o in ore)
    log.info(
        "meteotrentino.oraria",
        nodi=len(nodi),
        nodi_con_pluviometro=sum(p is not None for p in scelti),
        sensori=len(sensori),
        misure=misure,
        quota_teletrasmesse=round(sum(o.telemetry for o in ore) / misure, 3) if misure else 0.0,
    )
    return {
        ora: [None if p is None else valori[indice[p.idsensore]] for p in scelti]
        for ora, valori in per_sensore.items()
    }
