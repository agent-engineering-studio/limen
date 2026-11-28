"""Pioggia oraria misurata dai pluviometri ARPA Lombardia, per nodo (#505).

Il backtest frane gira sulla pioggia di un modello a ~9 km; questa è la
pioggia caduta nel pluviometro, per chiedersi quanto del mancato è del modello
e quanto del motore. Open data di Regione Lombardia (Socrata, CC0): anagrafica
``nf78-nj6b``, misure a 10 minuti in tre dataset per periodo. L'ultimo dei tre
si ferma a quando Regione lo ha aggiornato (a novembre 2026: il 1° marzo
2026); da lì in poi le misure stanno nel dataset dei sensori in tempo reale,
``647i-nhxk``, con le stesse colonne.

Le misure sono in **ora solare** (CET, UTC+1 tutto l'anno) e ogni valore è la
pioggia dei dieci minuti che finiscono all'ora indicata: un'ora ``(h-1, h]``
in UTC somma le righe con etichetta CET in ``(h, h+1]``.

Il portale non aggrega per ora (``date_trunc_ymdh`` non esiste in questa SoQL)
e un mese di dieci minuti su 250 sensori sono un milione di righe. Si chiedono
quindi due cose: le sole righe con pioggia, e il numero di righe valide per
sensore e giorno. Un giorno con almeno ``_COPERTURA_MINIMA`` delle sue misure
(144, meno ai capi della finestra) è misurato, e le sue ore senza righe di
pioggia valgono zero; un giorno con meno è ``None`` — un pluviometro fermo
non è un'ora asciutta.

La lettura e le regole sono di ``regional-raingauges`` (``lombardia``): qui
restano il client HTTP condiviso di Limen, i nomi italiani e il degrado.

Sola lettura: una sorgente che non risponde restituisce ``{}`` e logga
``integration.degraded``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import httpx
from regional_raingauges import lombardia as _rg
from regional_raingauges.stations import Station, distance_km

from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient, fetch_with_retry

log = get_logger(__name__)

BASE = _rg.BASE
ANAGRAFICA = _rg.REGISTER
DATASET = _rg.HISTORY
CORRENTE = _rg.CURRENT
_CET = _rg.CET
_PAGINA = 50_000


@dataclass(frozen=True, slots=True)
class Pluviometro:
    idsensore: str
    nome: str
    lon: float
    lat: float
    dal: date | None
    al: date | None
    quota_m: float | None = None


def pluviometro(s: Station) -> Pluviometro:
    """Una stazione di regional-raingauges con i nomi di Limen."""
    return Pluviometro(s.id, s.name, s.lon, s.lat, s.start, s.end, s.elevation_m)


def dataset_per(start: datetime, end: datetime) -> list[str]:
    """I dataset delle misure che coprono ``[start, end]``."""
    return _rg.datasets_for(start, end)


def associa(
    nodi: list[tuple[float, float]], pluviometri: list[Pluviometro], *, raggio_km: float
) -> list[Pluviometro | None]:
    """A ogni nodo il pluviometro più vicino entro ``raggio_km``, o nessuno."""
    out: list[Pluviometro | None] = []
    for n in nodi:
        vicino = min(pluviometri, key=lambda p: distance_km(n, (p.lon, p.lat)), default=None)
        dentro = vicino is not None and distance_km(n, (vicino.lon, vicino.lat)) <= raggio_km
        out.append(vicino if dentro else None)
    return out


def ore_dai_dieci_minuti(
    pioggia: list[tuple[str, str, float]],
    conteggi: list[tuple[str, date, int]],
    *,
    sensori: list[str],
    start: datetime,
    end: datetime,
) -> dict[datetime, list[float | None]]:
    """``regional_raingauges.lombardia.hourly_from_ten_minutes``."""
    return _rg.hourly_from_ten_minutes(pioggia, conteggi, ids=sensori, start=start, end=end)


async def _pagine(dataset: str, params: dict[str, str]) -> list[dict[str, Any]]:
    client = await SharedHttpClient.get()
    righe: list[dict[str, Any]] = []
    offset = 0
    while True:
        resp = await fetch_with_retry(
            "GET",
            f"{BASE}/{dataset}.json",
            client=client,
            params={**params, "$limit": str(_PAGINA), "$offset": str(offset)},
        )
        pagina: list[dict[str, Any]] = resp.json()
        righe.extend(pagina)
        if len(pagina) < _PAGINA:
            return righe
        offset += _PAGINA


class _Lombardia(_rg.Lombardia):
    """La fonte della libreria, con le pagine lette dal client condiviso di Limen."""

    async def _pages(self, dataset: str, params: dict[str, str]) -> list[dict[str, Any]]:
        return await _pagine(dataset, params)


def _fonte() -> _rg.Lombardia:
    # Il client della libreria non si usa: le pagine passano da `_pagine`.
    return _Lombardia(httpx.AsyncClient())


async def pluviometri(bbox: tuple[float, float, float, float]) -> list[Pluviometro]:
    """I pluviometri dell'anagrafica dentro ``bbox`` (lon/lat), storici compresi."""
    fonte = _fonte()
    try:
        return [pluviometro(s) for s in await fonte.stations(bbox)]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        log.warning("integration.degraded", source="arpa_lombardia", error=str(exc))
        return []
    finally:
        await fonte.aclose()


async def orarie(
    sensori: Sequence[str], start: datetime, end: datetime
) -> dict[datetime, list[float | None]]:
    """Ore UTC ``(h-1, h]`` in ``(start, end]`` → mm per sensore, nell'ordine di ``sensori``.

    Solleva sugli errori della sorgente: chi la chiama decide come degradare.
    """
    fonte = _fonte()
    try:
        return await fonte.hourly(list(sensori), start, end)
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

    Stessa forma di :meth:`MergingArchive.oraria`, così il backtest la passa a
    ``pioggia_dal_radar``: ``None`` dove il nodo non ha un pluviometro entro
    ``raggio_km`` o il pluviometro quel giorno non ha misurato.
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
    try:
        per_sensore = await orarie(sensori, start, end)
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        log.warning("integration.degraded", source="arpa_lombardia", error=str(exc))
        return {}
    indice = {s: k for k, s in enumerate(sensori)}
    log.info(
        "arpa_lombardia.oraria",
        nodi=len(nodi),
        nodi_con_pluviometro=sum(p is not None for p in scelti),
        sensori=len(sensori),
    )
    return {
        ora: [None if p is None else valori[indice[p.idsensore]] for p in scelti]
        for ora, valori in per_sensore.items()
    }
