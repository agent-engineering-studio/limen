"""``limen backtest-flood`` — rigioca i perimetri allagati Copernicus EMS (#64).

La domanda §2.5 posta all'alluvione: **nelle 72 h prima che l'acqua arrivasse,
quella cella era già in classe alta?** Hit, falsi allarmi, preavviso e — come
impone il progetto — il **tasso di base** accanto all'hit rate, perché un
modello che dichiara pericolo ogni giorno di novembre massimizza l'hit rate
senza discriminare niente.

**Due repliche, non una.** Il trigger pluviale è *previsionale*: guarda la
pioggia dei prossimi 72 h. Rigiocarlo con la pioggia poi osservata misurerebbe
il motore con una previsione perfetta e si prenderebbe un merito che il
sistema operativo non ha. Misurato a Faenza sul 17-19 settembre 2024: 208,7 mm
osservati, 157,1 previsti un giorno prima, 101,3 tre giorni prima — con la
soglia a 80 mm/72 h è la differenza fra un allarme e un silenzio. Quindi:

* ``issued``   — la previsione **come fu emessa** (`precipitation_previous_dayN`
  dell'archivio Open-Meteo): la skill operativa, quello che Limen avrebbe
  detto.
* ``observed``  — la pioggia poi caduta: il **tetto** raggiungibile con una
  previsione perfetta. Serve a sapere dove investire, sulle soglie o sul dato
  in ingresso.

L'archivio delle previsioni emesse parte da inizio febbraio 2024. Per gli
eventi precedenti (fra cui l'Emilia-Romagna di maggio 2023, il truth set più
grande) solo il tetto è misurabile, e il report lo dice invece di far passare
il tetto per skill.

Passo **giornaliero** e non orario: la finestra pluviale è 72 h e GloFAS è un
dato giornaliero, quindi rivalutare ogni ora costerebbe 24 volte tanto senza
aggiungere risoluzione.

Env:

* ``LIMEN_BACKTEST_FLOOD_AOI``    — una AOI; assente ⇒ tutte quelle con eventi.
* ``LIMEN_BACKTEST_FLOOD_START`` / ``_END`` — ISO; assenti ⇒ finestra dedotta
  dagli eventi dell'AOI.
* ``LIMEN_BACKTEST_FLOOD_LEVEL``  — livello che conta come allerta (default ``High``).
* ``LIMEN_BACKTEST_FLOOD_MODE``   — ``issued`` | ``observed`` | ``both`` (default).
* ``LIMEN_BACKTEST_FLOOD_NODE_DEG`` — passo del reticolo meteo (default 0.1°).
* ``LIMEN_BACKTEST_FLOOD_SOGLIE`` — ``locali`` (default: quelle del nodo,
  se `flood.yaml` le chiede e il nodo ha una climatologia) | ``nazionali``.
* ``LIMEN_BACKTEST_FLOOD_PORTATE`` — da dove vengono le portate storiche che
  mancano su disco: ``open-meteo`` (default; ``OPENMETEO__FLOOD_URL`` se c'è,
  altrimenti l'API pubblica, la **stessa quota** dello sweep e del riempimento
  notturno dei riferimenti) | ``ewds`` (l'EWDS di
  Copernicus, una griglia sull'Italia al mese, nessuna quota Open-Meteo; serve
  ``COPERNICUS__EWDS_KEY`` e il gruppo ``copernicus``; i mesi in
  ``LIMEN_EWDS_DIR``, default ``$DATA_ROOT/archivio/ewds``).
* ``LIMEN_BACKTEST_FLOOD_IDROMETRI`` — ``arpae`` aggiunge al ramo fluviale gli
  idrometri dell'Emilia-Romagna (#501): su ogni nodo con una stazione il
  rapporto di portata diventa ``max(GloFAS, idrometro)``, con il livello del
  **giorno prima** (quello che a mezzanotte c'è). Misura, non esercizio: nel
  motore entra solo se il confronto con la replica senza idrometri lo regge.
* ``LIMEN_BACKTEST_FLOOD_IDROMETRI_SOGLIE`` — ``piede,saturazione`` della rampa
  sul rapporto dell'idrometro (default ``2,5``), riportate sulla scala GloFAS
  di `flood.yaml`.

**Vaglio radar delle mappe (#713).** Se ``limen ems-verdicts`` ha scritto i
verdetti di ``copernicus-ems``, il report dà i punteggi due volte — su tutte le
mappe e senza quelle «to check» — più l'hit rate sulle sole celle d'acqua
confermata dal radar su mappe indipendenti. Senza verdetti le metriche sono
quelle di prima; l'area allagata per attivazione nella tabella del truth set
non somma più i prodotti di monitoraggio della stessa AOI (#713).

**Correzioni (#884).** Una data corretta in ``event_corrections`` su un evento
EMS (``ems:<attivazione>:<istat>``, o una segnalazione del suo gruppo) sposta
della stessa differenza i poligoni di quell'attivazione in quel comune. Un
doppione o un comune corretto non toccano i poligoni: l'acqua è stata vista lì.
Senza correzioni la verità è quella di prima, e il report lo dice nel truth set.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal

from copernicus_ems.ml import Scores
from glofas_ewds import peak_ratios, reference_before

from limen.cli import provenienza
from limen.cli.backtest import gemello_metriche
from limen.config.percorsi import radice_dati
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    DynamicInputs,
    RiskLevel,
    StaticFactors,
)
from limen.core.scoring.flood.engine import FloodScoringEngine
from limen.core.scoring.flood.trigger import fluvial_trigger
from limen.core.scoring.regional_thresholds import (
    FloodThresholds,
    FluvialBlock,
    load_hazard_thresholds,
)
from limen.data.db import acquire, lifespan_pool
from limen.data.migrate import run_migrations
from limen.data.repos import ems_verdetti_repo, flood_events_repo, pioggia_climatologia_repo
from limen.data.repos.catalogo_verita_repo import (
    PolygonOverlay,
    overlaid_floods,
    polygon_overlay,
)
from limen.data.repos.ems_verdetti_repo import VerdettoBacktest
from limen.data.repos.flood_events_repo import ActivationSummary
from limen.integrations._http import SharedHttpClient
from limen.integrations.arpae import idrometri
from limen.integrations.copernicus_ems.client import catalogue_provenance
from limen.integrations.copernicus_ems.verdetti import DA_RIGUARDARE
from limen.integrations.openmeteo import archivio_portate
from limen.integrations.openmeteo.flood import MIN_REFERENCE_DAYS

log = get_logger(__name__)

#: Dove finisce il report. Configurabile perche' dentro un container la
#: directory di lavoro non e' scrivibile: il primo giro di questo backtest
#: ha calcolato per tre minuti e poi e' morto su `mkdir: Permission denied`.
REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))

_AOI_ENV = "LIMEN_BACKTEST_FLOOD_AOI"
_START_ENV = "LIMEN_BACKTEST_FLOOD_START"
_END_ENV = "LIMEN_BACKTEST_FLOOD_END"
_LEVEL_ENV = "LIMEN_BACKTEST_FLOOD_LEVEL"
_MODE_ENV = "LIMEN_BACKTEST_FLOOD_MODE"
_NODE_ENV = "LIMEN_BACKTEST_FLOOD_NODE_DEG"
_SOGLIE_ENV = "LIMEN_BACKTEST_FLOOD_SOGLIE"
_PORTATE_ENV = "LIMEN_BACKTEST_FLOOD_PORTATE"
_IDROMETRI_ENV = "LIMEN_BACKTEST_FLOOD_IDROMETRI"
_IDROMETRI_SOGLIE_ENV = "LIMEN_BACKTEST_FLOOD_IDROMETRI_SOGLIE"
#: Piede e saturazione sul rapporto dell'idrometro, (h - p05) / (p90 - p05).
#: Il piede a 2 è dove la misura del 12/11/2026 separava già (il giorno prima,
#: 53% dei giorni di piena contro 7,4% dei qualunque, Emilia-Romagna 2024).
_IDROMETRI_SOGLIE = (2.0, 5.0)
#: Un anno di livelli prima della finestra, come per `limen measure-river-gauges`.
_IDROMETRI_MINIMO_GIORNI = 365

#: Passo del reticolo meteo. 0.1° (~11 km) come il resto della pipeline flood.
_DEFAULT_NODE_DEG = 0.1

#: Giorni di coda prima del primo evento, per avere allerte da misurare e
#: giornate tranquille in cui contare i falsi allarmi.
_PAD_BEFORE_DAYS = 14
_PAD_AFTER_DAYS = 3

#: Inizio dell'archivio delle previsioni emesse di Open-Meteo (misurato: le
#: variabili `previous_dayN` sono vuote a metà gennaio 2024 e piene dal 1°
#: febbraio). Prima di questa data la modalità `issued` non è misurabile.
ISSUED_ARCHIVE_START = date(2024, 2, 1)

Mode = Literal["issued", "observed"]

_LEVEL_ORDER = (
    RiskLevel.None_,
    RiskLevel.Low,
    RiskLevel.Moderate,
    RiskLevel.High,
    RiskLevel.VeryHigh,
)


def _at_least(level: RiskLevel, threshold: RiskLevel) -> bool:
    return _LEVEL_ORDER.index(level) >= _LEVEL_ORDER.index(threshold)


#: ``Scores`` è immutabile: un solo zero condiviso come default.
_NESSUNA_CELLA = Scores.zero()


@dataclass(frozen=True, slots=True)
class FloodBacktestMetrics:
    aoi_id: str
    mode: Mode
    truth_cells: int
    days: int
    cells_scored: int
    hits: int
    misses: int
    #: Sequenze contigue di allerta. Descrittivo: quanti avvisi distinti.
    alert_episodes: int
    #: Cella-giorno di allerta seguita dall'evento entro l'orizzonte.
    true_days: int
    #: Cella-giorno di allerta su area osservata e trovata asciutta.
    false_days: int
    #: Cella-giorno che nessun passaggio satellitare ha coperto entro
    #: l'orizzonte. Non sono falsi: sono senza risposta, e contarli fra i
    #: falsi è ciò che produsse un FAR del 100% al primo giro.
    unverifiable_days: int
    hit_rate: float
    far: float
    mean_lead_hours: float
    #: Quota di giornate in cui una cella poi allagata era in allerta comunque.
    #: È il metro dell'hit rate: senza, un modello che grida al lupo ogni
    #: giorno di piena passerebbe per bravo.
    base_rate: float
    #: Giorni-cella di allerta per ramo dominante.
    pluvial_driven: int
    fluvial_driven: int
    measurable: bool
    #: Inizio effettivo della replica: `issued` parte dall'archivio delle
    #: previsioni emesse, che comincia dopo la finestra degli eventi.
    window_start: date | None
    #: Tabella di contingenza **per cella** sull'intera finestra, con la classe
    #: di ``copernicus_ems.ml``: CSI, POD, FAR e bias dello stesso modello che
    #: misurano le mappe satellitari. Le celle allertate che nessun passaggio
    #: ha verificato stanno in ``unobserved_predicted``, mai fra i falsi.
    #: L'area del pixel è 0: si contano celle, non km².
    celle: Scores = _NESSUNA_CELLA
    #: Giornate-cella sopra il livello fermate dal cancello sotto «Alto».
    gated: int = 0


def _unmeasurable(aoi_id: str, mode: Mode, *, days: int) -> FloodBacktestMetrics:
    """Replica non misurabile: dato assente, non modello sbagliato."""
    return FloodBacktestMetrics(
        aoi_id=aoi_id,
        mode=mode,
        truth_cells=0,
        days=days,
        cells_scored=0,
        hits=0,
        misses=0,
        alert_episodes=0,
        true_days=0,
        false_days=0,
        unverifiable_days=0,
        hit_rate=0.0,
        far=0.0,
        mean_lead_hours=0.0,
        base_rate=0.0,
        pluvial_driven=0,
        fluvial_driven=0,
        measurable=False,
        window_start=None,
    )


@dataclass(frozen=True, slots=True)
class _Cell:
    static: StaticFactors
    node: int


# ---------------------------------------------------------------------------
# Letture dal database
# ---------------------------------------------------------------------------
async def _fetch_cells(
    aoi_id: str, *, floor: float, keep: set[str] | None = None
) -> list[tuple[StaticFactors, float, float]]:
    """Celle con la suscettibilità che il motore userebbe, e il centroide.

    Due filtri, entrambi **esatti** e non approssimazioni.

    Le celle sotto ``susceptibility.floor`` sono escluse alla fonte: il motore
    le manda a zero qualunque pioggia faccia, quindi tenerle vorrebbe dire
    valutare per giorni delle celle il cui esito è già noto. Una cella non
    mappata **resta** dentro con `unmapped`: "non studiato" non è "non
    allagabile", ed è una scelta del motore che il backtest deve rispettare.

    ``keep`` restringe alle celle che possono entrare in una metrica: quelle
    allagate e quelle dentro una maschera di osservazione. Una cella che non è
    né l'una né l'altra non può essere un hit (non è verità) né un falso
    allarme (nessuno ha guardato): produce solo giorni `non verificabili`, che
    sono già fuori da tutti i denominatori. Escluderle non cambia un numero e
    porta il Piemonte da 26.140 celle a 84 — cioè da una richiesta che
    Open-Meteo rifiuta con 429 a una che serve.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT c.cell_id, c.flood_hazard_norm, c.imperviousness_norm, c.slope_deg,
                   c.quota_sul_fondo_m,
                   c.water_wetness_temp,
                   ST_X(ST_Centroid(g.geom)) AS lon,
                   ST_Y(ST_Centroid(g.geom)) AS lat
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
              AND (c.flood_hazard_norm IS NULL OR c.flood_hazard_norm >= $2)
              AND ($3::text[] IS NULL OR c.cell_id = ANY($3::text[]))
            """,
            aoi_id,
            floor,
            None if keep is None else sorted(keep),
        )
    out: list[tuple[StaticFactors, float, float]] = []
    for r in rows:
        static = StaticFactors(
            cell_id=str(r["cell_id"]),
            flood_hazard_norm=(
                float(r["flood_hazard_norm"]) if r["flood_hazard_norm"] is not None else None
            ),
            imperviousness_norm=(
                float(r["imperviousness_norm"]) if r["imperviousness_norm"] is not None else None
            ),
            # La pendenza serve alla suscettibilità pluviale (#198): senza, il
            # backtest misurerebbe un motore diverso da quello in produzione.
            slope_deg=float(r["slope_deg"]) if r["slope_deg"] is not None else None,
            # Il blocco `terrain` di flood.yaml la legge (#469): senza, il
            # backtest misurerebbe un motore diverso.
            quota_sul_fondo_m=(
                float(r["quota_sul_fondo_m"]) if r["quota_sul_fondo_m"] is not None else None
            ),
            water_wetness_temp=(
                float(r["water_wetness_temp"]) if r["water_wetness_temp"] is not None else None
            ),
        )
        out.append((static, float(r["lon"]), float(r["lat"])))
    return out


async def _aois_with_events() -> list[str]:
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT DISTINCT g.aoi_id
            FROM flood_events e
            JOIN grid_cells g ON ST_Intersects(g.geom, e.geom)
            ORDER BY 1
            """
        )
    return [str(r["aoi_id"]) for r in rows]


async def _event_windows(
    aoi_id: str, overlay: PolygonOverlay | None = None
) -> list[tuple[datetime, datetime]]:
    """Una finestra per evento, sovrapposizioni unite.

    Non una finestra continua dal primo all'ultimo evento. Sull'Emilia-Romagna
    sarebbero 554 giorni contro i 51 che contengono davvero qualcosa, e
    Open-Meteo risponde 429 alla richiesta che ne consegue.

    Non si perde niente di misurabile: un giorno di allerta entra nel FAR solo
    se un passaggio satellitare lo copre entro l'orizzonte, e i passaggi ci
    sono soltanto attorno agli eventi. La finestra continua comprerebbe mesi
    di giornate `non verificabili`, che sono già escluse dal denominatore.

    ``overlay``: le date corrette da ``event_corrections`` (#884).
    """
    sql, extra = overlaid_floods(
        """
        SELECT DISTINCT e.event_time
        FROM flood_events e
        JOIN grid_cells g ON ST_Intersects(g.geom, e.geom)
        WHERE g.aoi_id = $1
        ORDER BY 1
        """,
        overlay,
        2,
    )
    async with acquire() as conn:
        rows = await conn.fetch(sql, aoi_id, *extra)
    spans = [
        (
            r["event_time"] - timedelta(days=_PAD_BEFORE_DAYS),
            r["event_time"] + timedelta(days=_PAD_AFTER_DAYS),
        )
        for r in rows
    ]
    merged: list[tuple[datetime, datetime]] = []
    for lo, hi in spans:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


# ---------------------------------------------------------------------------
# Meteo storico
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _NodeSeries:
    """Serie per nodo, già ridotte a un valore per giorno."""

    #: Accumulo 72 h dal giorno d, come previsto **il giorno d**.
    rain_issued: dict[date, float]
    #: Accumulo 72 h dal giorno d, come poi osservato.
    rain_observed: dict[date, float]
    #: Umidità del suolo 0-7 cm a mezzanotte del giorno d.
    soil: dict[date, float]
    #: Rapporto portata: picco dei 7 giorni seguenti / piena ordinaria del
    #: nodo, misurata sul suo storico **prima** della finestra di replay.
    discharge_ratio: dict[date, float]


def _daily_sums(stamps: Sequence[str], values: Sequence[float | None]) -> dict[date, float]:
    out: dict[date, float] = {}
    for stamp, value in zip(stamps, values, strict=False):
        if value is None:
            continue
        day = datetime.fromisoformat(str(stamp)).date()
        out[day] = out.get(day, 0.0) + float(value)
    return out


def _midnight_values(stamps: Sequence[str], values: Sequence[float | None]) -> dict[date, float]:
    out: dict[date, float] = {}
    for stamp, value in zip(stamps, values, strict=False):
        if value is None:
            continue
        when = datetime.fromisoformat(str(stamp))
        if when.hour == 0:
            out[when.date()] = float(value)
    return out


def _accumulate_72h(
    day0: dict[date, float], day1: dict[date, float], day2: dict[date, float]
) -> dict[date, float]:
    """Somma dei tre giorni, ognuno preso dalla previsione emessa il primo.

    ``precipitation_previous_dayN`` dà, per un'ora, la previsione di N giorni
    prima. Quindi l'accumulo 72 h *come emesso il giorno d* è: il giorno d
    dalla corsa di d, il giorno d+1 dalla corsa di d (= `previous_day1` letto
    su d+1), il giorno d+2 dalla corsa di d (= `previous_day2` letto su d+2).
    Ricomporlo così è ciò che distingue una previsione da un consuntivo.
    """
    out: dict[date, float] = {}
    for day in day0:
        first = day0.get(day)
        second = day1.get(day + timedelta(days=1))
        third = day2.get(day + timedelta(days=2))
        if first is None or second is None or third is None:
            continue
        out[day] = first + second + third
    return out


def _accumulate_observed(daily: dict[date, float]) -> dict[date, float]:
    out: dict[date, float] = {}
    for day in daily:
        parts = [daily.get(day + timedelta(days=k)) for k in (0, 1, 2)]
        if any(p is None for p in parts):
            continue
        out[day] = sum(p for p in parts if p is not None)
    return out


def _fluvial_config() -> FluvialBlock:
    """Il blocco fluviale della configurazione alluvione.

    Letto qui e non ricopiato: il backtest deve misurare con lo stesso metro
    con cui il sistema decide, percentile compreso.
    """
    loaded = load_hazard_thresholds(HazardType.FLOOD)
    if not isinstance(loaded, FloodThresholds):  # pragma: no cover - schema garantito
        raise TypeError(f"flood.yaml non è una configurazione alluvione: {type(loaded).__name__}")
    return loaded.fluvial


#: Serie gia' scaricate in questa esecuzione, per (nodi, inizio, fine).
#: Le due repliche `issued` e `observed` girano sulle stesse finestre e
#: chiedevano quindi due volte gli stessi due anni di portate per 135 nodi:
#: Open-Meteo risponde 429 alla seconda tornata, e una finestra senza
#: riferimento e' una finestra col ramo fluviale spento — cioe' una misura
#: che non vale. Misurato: 4 richieste su 8 respinte.
_SERIES_CACHE: dict[tuple[tuple[tuple[float, float], ...], date, date], list[_NodeSeries]] = {}

#: Le portate si leggono una volta per **tutte** le finestre, e restano su
#: disco (#478): sono l'oggetto piu' costoso del backtest — due anni di storia
#: per nodo, perche' il riferimento fluviale e' un percentile pluriennale
#: (#108) — non dipendono dalla finestra, e vengono dall'API pubblica, che con
#: un 429 spegneva il ramo fluviale proprio dove andava misurato.


async def _fetch_discharges(
    nodes: list[tuple[float, float]], *, start: date, end: date
) -> dict[int, dict[date, float]]:
    """Portata giornaliera per nodo su tutto l'arco richiesto.

    Dal disco (`integrations/openmeteo/archivio_portate.py`) per i nodi che
    coprono l'arco; gli altri si chiedono **insieme** all'API, sull'arco
    allargato a quello che avevano, e si salvano. Riusare una serie piu' corta
    di quella richiesta darebbe finestre senza portata senza dirlo, che e' il
    modo peggiore di sbagliare: il ramo fluviale risulterebbe spento e il
    report non lo saprebbe.
    """
    fonte = os.getenv(_PORTATE_ENV, "open-meteo")
    base = archivio_portate.cartella(fonte)
    out: dict[int, dict[date, float]] = {}
    mancanti: list[int] = []
    lo, hi = start, end
    for index, nodo in enumerate(nodes):
        salvata = archivio_portate.leggi(base, nodo)
        if salvata is not None and salvata.copre(start, end):
            out[index] = salvata.portate
            continue
        mancanti.append(index)
        if salvata is not None:
            lo, hi = min(lo, salvata.dal), max(hi, salvata.al)

    salvati = 0
    if mancanti and fonte == "ewds":
        per_nodo = await _portate_ewds([nodes[i] for i in mancanti], start=lo, end=hi)
        for k, index in enumerate(mancanti):
            out[index] = per_nodo[k]
            salvati += archivio_portate.scrivi(
                base, nodes[index], archivio_portate.SerieNodo(dal=lo, al=hi, portate=per_nodo[k])
            )
    elif mancanti:
        from limen.integrations.openmeteo.flood import OpenMeteoFloodClient, flood_url

        flow = await OpenMeteoFloodClient().fetch_grid(
            flood_url(),
            [nodes[i] for i in mancanti],
            {
                "daily": "river_discharge",
                "start_date": lo.isoformat(),
                "end_date": hi.isoformat(),
                "timezone": "UTC",
            },
            "backtest_flood.discharge",
        )
        for k, index in enumerate(mancanti):
            river = (flow[k] if k < len(flow) else {}).get("daily") or {}
            serie: dict[date, float] = {}
            for stamp, value in zip(
                river.get("time") or [], river.get("river_discharge") or [], strict=False
            ):
                if value is not None:
                    serie[date.fromisoformat(str(stamp))] = float(value)
            out[index] = serie
            salvati += archivio_portate.scrivi(
                base, nodes[index], archivio_portate.SerieNodo(dal=lo, al=hi, portate=serie)
            )
    log.info(
        "backtest_flood.discharges",
        fonte=fonte,
        nodes=len(nodes),
        start=str(start),
        end=str(end),
        dal_disco=len(nodes) - len(mancanti),
        richiesti=len(mancanti),
        salvati=salvati,
        with_series=sum(1 for v in out.values() if v),
    )
    return out


async def _portate_ewds(
    nodes: list[tuple[float, float]], *, start: date, end: date
) -> list[dict[date, float]]:
    """La portata giornaliera dei nodi dall'EWDS di Copernicus, un mese per file.

    I mesi già scaricati in ``LIMEN_EWDS_DIR`` non si richiedono; la coda
    dell'EWDS può tenere un mese in attesa per ore, quindi il download gira in
    un thread. La cella è quella che Open-Meteo serve (`glofas-ewds`), così una
    portata EWDS e una Open-Meteo dello stesso nodo sono lo stesso numero.
    """
    from glofas_ewds import discharge_by_day

    from limen.config.percorsi import radice_dati
    from limen.config.settings import get_settings
    from limen.integrations.copernicus import ewds_glofas

    cfg = get_settings().copernicus
    if cfg.ewds_key is None or not cfg.attivo:
        raise RuntimeError("portate dall'EWDS: manca COPERNICUS__EWDS_KEY")
    cartella = Path(os.getenv("LIMEN_EWDS_DIR") or radice_dati() / "archivio" / "ewds")
    client = ewds_glofas.nuovo_client(cfg.ewds_url, cfg.ewds_key.get_secret_value())
    files = await asyncio.to_thread(ewds_glofas.scarica, cartella, start, end, client=client)
    per_nodo = await asyncio.to_thread(discharge_by_day, files, nodes, start=start, end=end)
    return [per_nodo.get(n, {}) for n in nodes]


async def _fetch_node_series(
    nodes: list[tuple[float, float]], *, start: date, end: date
) -> list[_NodeSeries]:
    """Una serie per nodo: previsioni emesse, osservato, suolo, portata."""
    chiave = (tuple(nodes), start, end)
    if chiave in _SERIES_CACHE:
        log.info("backtest_flood.series_cached", nodes=len(nodes), start=str(start), end=str(end))
        return _SERIES_CACHE[chiave]
    from limen.integrations.openmeteo.client import historical_forecast_url
    from limen.integrations.openmeteo.flood import OpenMeteoFloodClient

    client = OpenMeteoFloodClient()
    # +3 giorni: l'accumulo a 72 h del penultimo giorno guarda oltre la fine.
    fetch_end = end + timedelta(days=3)
    hist = await client.fetch_grid(
        historical_forecast_url(),
        nodes,
        {
            "hourly": (
                "precipitation,precipitation_previous_day1,"
                "precipitation_previous_day2,soil_moisture_0_to_7cm"
            ),
            "start_date": start.isoformat(),
            "end_date": fetch_end.isoformat(),
            "timezone": "UTC",
        },
        "backtest_flood.history",
    )
    fluvial = _fluvial_config()
    # Le portate arrivano dall'unico scarico per tutto l'arco: qui si ritaglia.
    per_nodo = await _fetch_discharges(
        nodes,
        start=start - timedelta(days=fluvial.reference_window_days),
        end=fetch_end,
    )
    discharges = [per_nodo.get(i, {}) for i in range(len(nodes))]
    dropped = 0

    out: list[_NodeSeries] = []
    for index in range(len(nodes)):
        point = hist[index] if index < len(hist) else {}
        hourly = point.get("hourly") or {}
        stamps = hourly.get("time") or []
        day0 = _daily_sums(stamps, hourly.get("precipitation") or [])
        day1 = _daily_sums(stamps, hourly.get("precipitation_previous_day1") or [])
        day2 = _daily_sums(stamps, hourly.get("precipitation_previous_day2") or [])
        soil = _midnight_values(stamps, hourly.get("soil_moisture_0_to_7cm") or [])

        discharge = discharges[index]
        # La piena ordinaria dai soli giorni prima della finestra (#108): un
        # riferimento che contiene i giorni giudicati saprebbe già dell'evento.
        reference = reference_before(
            discharge, start, p=fluvial.reference_percentile, min_days=MIN_REFERENCE_DAYS
        )
        if reference is None:
            # Nessuna piena ordinaria misurabile qui: `None`, che il trigger
            # legge come assenza di segnale e non come fiume in secca.
            ratios: dict[date, float] = {}
            dropped += 1
        else:
            ratios = peak_ratios(discharge, reference)

        out.append(
            _NodeSeries(
                rain_issued=_accumulate_72h(day0, day1, day2),
                rain_observed=_accumulate_observed(day0),
                soil=soil,
                discharge_ratio=ratios,
            )
        )
    log.info(
        "backtest_flood.nodes",
        nodes=len(nodes),
        without_river=dropped,
        reference_percentile=fluvial.reference_percentile,
        reference_window_days=fluvial.reference_window_days,
    )
    _SERIES_CACHE[chiave] = out
    return out


def idrometro_come_portata(
    rapporto: float, *, piede: float, saturazione: float, fluvial: FluvialBlock
) -> float:
    """Il rapporto di un idrometro riportato sulla scala del rapporto GloFAS.

    Le due scale non sono la stessa: GloFAS è il picco dei 7 giorni seguenti
    sulla piena ordinaria, l'idrometro il livello sopra il fondo sulla piena
    ordinaria sopra il fondo. Il piede dell'idrometro cade su `normal_ratio`
    e la sua saturazione su `saturation_ratio`, linearmente: `fluvial_trigger`
    dà così sull'idrometro la rampa delle sue soglie, e il massimo con GloFAS
    confronta due grandezze sulla stessa rampa.
    """
    passo = (rapporto - piede) / (saturazione - piede)
    return max(
        0.0, fluvial.normal_ratio + passo * (fluvial.saturation_ratio - fluvial.normal_ratio)
    )


def con_idrometri(
    series: Sequence[_NodeSeries], per_nodo: dict[int, dict[date, float]]
) -> list[_NodeSeries]:
    """Le serie con ``max(GloFAS, idrometro del giorno prima)`` come rapporto di portata."""
    out: list[_NodeSeries] = []
    for index, node in enumerate(series):
        livelli = per_nodo.get(index)
        if not livelli:
            out.append(node)
            continue
        ratio = dict(node.discharge_ratio)
        for giorno, valore in livelli.items():
            dopo = giorno + timedelta(days=1)
            ratio[dopo] = max(valore, ratio.get(dopo, valore))
        out.append(replace(node, discharge_ratio=ratio))
    return out


def _soglie_idrometri() -> tuple[float, float]:
    raw = os.getenv(_IDROMETRI_SOGLIE_ENV)
    if not raw:
        return _IDROMETRI_SOGLIE
    piede, saturazione = (float(x) for x in raw.split(","))
    if saturazione <= piede:
        raise ValueError(f"{_IDROMETRI_SOGLIE_ENV}: la saturazione va sopra il piede")
    return piede, saturazione


async def _idrometri_per_nodo(
    nodes: Sequence[tuple[float, float]],
    *,
    inizio: date,
    fine: date,
    spacing: float,
    fluvial: FluvialBlock,
    soglie: tuple[float, float],
) -> dict[int, dict[date, float]]:
    """Il rapporto degli idrometri Arpae per nodo, già sulla scala GloFAS.

    Una stazione va al nodo del reticolo su cui cade, come una cella; più
    stazioni sullo stesso nodo danno il massimo. Il riferimento è la storia
    della stazione **prima** di ``inizio``.
    """
    livelli, mancati = await idrometri.livelli(
        inizio - timedelta(days=fluvial.reference_window_days),
        fine,
        cartella=radice_dati() / "archivio" / "arpae",
    )
    indice = {_node_key(lon, lat, spacing=spacing): i for i, (lon, lat) in enumerate(nodes)}
    piede, saturazione = soglie
    out: dict[int, dict[date, float]] = {}
    stazioni = 0
    for chiave, giorni in livelli.massimi.items():
        stazione = livelli.stazioni[chiave]
        nodo = indice.get(_node_key(stazione.lon, stazione.lat, spacing=spacing))
        if nodo is None:
            continue
        rapporti = idrometri.rapporti(
            giorni,
            prima_di=inizio,
            percentile=fluvial.reference_percentile,
            minimo_giorni=_IDROMETRI_MINIMO_GIORNI,
        )
        if not rapporti:
            continue
        stazioni += 1
        mio = out.setdefault(nodo, {})
        for giorno, rapporto in rapporti.items():
            valore = idrometro_come_portata(
                rapporto, piede=piede, saturazione=saturazione, fluvial=fluvial
            )
            mio[giorno] = max(valore, mio.get(giorno, valore))
    log.info(
        "backtest_flood.idrometri",
        stazioni=stazioni,
        nodi=len(out),
        mesi_mancati=len(mancati),
    )
    return out


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------
def _days(start: datetime, end: datetime) -> list[date]:
    out: list[date] = []
    day = start.date()
    while day <= end.date():
        out.append(day)
        day += timedelta(days=1)
    return out


def _node_key(lon: float, lat: float, *, spacing: float) -> tuple[int, int]:
    """Indice del punto di reticolo **globale** più vicino.

    Sostituisce una scansione ``nearest_node`` su tutti i nodi del bbox: su
    Emilia-Romagna erano 23.214 celle per 675 nodi, 15,7 milioni di confronti
    per un risultato che l'aritmetica dà esatto. E soprattutto i nodi nascono
    dalle celle e non dal rettangolo: il bbox dell'Emilia-Romagna arriva a
    9,1° E, che è Lombardia, e chiedere quei punti a Open-Meteo era metà del
    peso della richiesta che tornava 429.

    Resta il reticolo globale di :func:`build_snapped_nodes`, quindi
    l'identità di un nodo dipende dal passo e non dai confini dell'AOI.
    """
    return (round(lon / spacing), round(lat / spacing))


def _nodes_from_cells(
    cells: Sequence[tuple[StaticFactors, float, float]], *, spacing: float
) -> tuple[list[tuple[float, float]], list[int]]:
    """``(nodi, indice del nodo per cella)`` dalle celle effettivamente presenti."""
    index_by_key: dict[tuple[int, int], int] = {}
    nodes: list[tuple[float, float]] = []
    per_cell: list[int] = []
    for _, lon, lat in cells:
        key = _node_key(lon, lat, spacing=spacing)
        position = index_by_key.get(key)
        if position is None:
            position = len(nodes)
            index_by_key[key] = position
            nodes.append((key[0] * spacing, key[1] * spacing))
        per_cell.append(position)
    return nodes, per_cell


@dataclass(slots=True)
class _Tally:
    """Tallies grezzi, sommabili fra finestre. Le percentuali si fanno alla fine."""

    #: Giorni di allerta per cella, uniti su tutte le finestre.
    alert_days: dict[str, list[date]]
    #: Celle di verità incontrate, con il primo evento.
    truth: dict[str, datetime]
    truth_cell_days: int
    truth_alert_days: int
    days: int
    measurable: bool
    #: Quale ramo ha portato l'allerta. Serve per ritarare con una prova
    #: invece che a intuito: un FAR alto per colpa del rapporto di portata si
    #: corregge sul ramo fluviale, e toccare la soglia pluviale non lo
    #: sposterebbe di un punto.
    pluvial_driven: int = 0
    fluvial_driven: int = 0
    #: Giornate-cella sopra il livello ma fermate dal cancello sotto «Alto».
    gated: int = 0
    #: ``truth_cell_days`` e ``truth_alert_days`` per cella: servono a
    #: ricalcolare il tasso di base su un sottoinsieme della verità (#713).
    truth_days_by_cell: dict[str, int] = field(default_factory=dict)
    truth_alert_by_cell: dict[str, int] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> _Tally:
        return cls({}, {}, 0, 0, 0, False)

    def merge(self, other: _Tally) -> None:
        for cell_id, days in other.alert_days.items():
            self.alert_days.setdefault(cell_id, []).extend(days)
        self.truth.update(other.truth)
        self.truth_cell_days += other.truth_cell_days
        self.truth_alert_days += other.truth_alert_days
        self.days += other.days
        self.measurable = self.measurable or other.measurable
        self.pluvial_driven += other.pluvial_driven
        self.fluvial_driven += other.fluvial_driven
        self.gated += other.gated
        for cell_id, n in other.truth_days_by_cell.items():
            self.truth_days_by_cell[cell_id] = self.truth_days_by_cell.get(cell_id, 0) + n
        for cell_id, n in other.truth_alert_by_cell.items():
            self.truth_alert_by_cell[cell_id] = self.truth_alert_by_cell.get(cell_id, 0) + n


def _replay(
    *,
    aoi_id: str,
    mode: Mode,
    cells: Sequence[tuple[StaticFactors, float, float]],
    cell_node: Sequence[int],
    series: Sequence[_NodeSeries],
    truth: dict[str, datetime],
    start: datetime,
    end: datetime,
    alert_level: RiskLevel,
    thresholds: FloodThresholds,
    engine: FloodScoringEngine,
    quantili_nodo: Sequence[tuple[float, ...] | None] = (),
) -> _Tally:
    """Rigioca una finestra e restituisce i tallies.

    ``quantili_nodo`` (allineati ai nodi) danno le soglie locali della pioggia;
    vuoto ⇒ soglie nazionali. Il pre-filtro sulla soglia nazionale resta
    esatto: le soglie locali non scendono mai sotto di essa (`floor_mm`).
    """
    tally = _Tally.empty()
    tally.truth = dict(truth)

    for day in _days(start, end):
        tally.days += 1
        # Pre-filtro esatto, non un'euristica: il punteggio è
        # `suscettibilita * max(pluviale, fluviale)`, e `pluvial_trigger`
        # restituisce 0 sotto `threshold_mm` a prescindere da suolo e
        # impermeabilizzazione. Se entrambi i segnali sono sotto soglia su un
        # nodo, ogni cella di quel nodo vale zero: valutarle sarebbe lavoro
        # per un esito già noto.
        active: dict[int, tuple[float | None, float | None, float]] = {}
        for index, node in enumerate(series):
            rain = (node.rain_issued if mode == "issued" else node.rain_observed).get(day)
            ratio = node.discharge_ratio.get(day)
            if rain is not None:
                tally.measurable = True
            rain_hot = rain is not None and rain > thresholds.pluvial.threshold_mm
            flow_hot = fluvial_trigger(ratio, fluvial=thresholds.fluvial) > 0.0
            if rain_hot or flow_hot:
                active[index] = (rain, ratio, node.soil.get(day, float("nan")))

        moment = datetime.combine(day, time(0, 0), tzinfo=UTC)
        for position, (static, _lon, _lat) in enumerate(cells):
            is_truth = static.cell_id in truth
            if is_truth:
                tally.truth_cell_days += 1
                tally.truth_days_by_cell[static.cell_id] = (
                    tally.truth_days_by_cell.get(static.cell_id, 0) + 1
                )
            hot = active.get(cell_node[position])
            if hot is None:
                continue
            rain, ratio, soil = hot
            bundle = CellFeatureBundle(
                aoi_id=aoi_id,
                cell_id=static.cell_id,
                static=static,
                dynamic=DynamicInputs(
                    valuation_time=moment,
                    flood_forecast_rain_72h_mm=rain,
                    river_discharge_ratio=ratio,
                    flood_rain_quantiles=(
                        quantili_nodo[cell_node[position]] if quantili_nodo else None
                    ),
                    # NaN è il segnaposto di "il nodo non ha umidità per quel
                    # giorno": il trigger tratta None come a metà fra asciutto
                    # e saturo, che è la scelta giusta e documentata.
                    soil_moisture_0_7=None if soil != soil else soil,
                ),
            )
            scored = engine.score(bundle)
            if not _at_least(scored.level, alert_level):
                continue
            # Il cancello degli avvisi sotto «Alto» (#477), come in
            # `alert_dispatch`: senza, la replica a «Moderato» contava avvisi
            # che la produzione non spedisce.
            if (
                not _at_least(scored.level, RiskLevel.High)
                and scored.breakdown.predisposition() < thresholds.alerts.min_predisposition
            ):
                tally.gated += 1
                continue
            tally.alert_days.setdefault(static.cell_id, []).append(day)
            if scored.breakdown.pluvial >= scored.breakdown.fluvial:
                tally.pluvial_driven += 1
            else:
                tally.fluvial_driven += 1
            if is_truth:
                tally.truth_alert_days += 1
                tally.truth_alert_by_cell[static.cell_id] = (
                    tally.truth_alert_by_cell.get(static.cell_id, 0) + 1
                )
    return tally


def conta_hit(
    truth: Mapping[str, datetime],
    alert_days: Mapping[str, Sequence[date]],
    *,
    lead_max_hours: float,
) -> tuple[int, list[float]]:
    """Hit e preavvisi: la prima allerta dentro l'orizzonte prima dell'evento."""
    hits = 0
    leads: list[float] = []
    for cell_id, event_time in truth.items():
        earliest: datetime | None = None
        for day in alert_days.get(cell_id, []):
            moment = datetime.combine(day, time(0, 0), tzinfo=UTC)
            lead = (event_time - moment).total_seconds() / 3600.0
            if 0 < lead <= lead_max_hours:
                earliest = moment if earliest is None else min(earliest, moment)
        if earliest is None:
            continue
        hits += 1
        leads.append((event_time - earliest).total_seconds() / 3600.0)
    return hits, leads


def _metrics(
    *,
    aoi_id: str,
    mode: Mode,
    tally: _Tally,
    observed: dict[str, list[datetime]],
    cells_scored: int,
    window_start: date | None,
    thresholds: FloodThresholds,
) -> FloodBacktestMetrics:
    lead_max_hours = float(thresholds.pluvial.window_hours)
    hits, leads = conta_hit(tally.truth, tally.alert_days, lead_max_hours=lead_max_hours)

    # FAR per **cella-giorno di allerta**, e non per episodio.
    #
    # L'episodio sembrava l'unità giusta — una tempesta è un avviso, non
    # trenta — ma giudicarlo dal giorno in cui comincia sbaglia proprio i casi
    # che contano: un'allerta accesa per diciotto giorni è un episodio che
    # inizia il 3 aprile, e l'acqua arrivata il 17 cade fuori dalle sue 72 h.
    # Sul Piemonte dava 12 hit e 0 episodi veri: due numeri che non possono
    # stare insieme. La cella-giorno non ha bordi da sbagliare, ed è anche il
    # carico che l'operatore sopporta davvero — la stessa quantità che il
    # governo degli alert (#59) limita.
    #
    # Un giorno di allerta entra nel FAR solo se **qualcuno ha guardato**:
    # dentro una maschera EMS l'assenza di poligono allagato è un "non
    # allagato" osservato, fuori non è informazione. Senza la distinzione il
    # Piemonte misurava FAR 100% con 10.021 avvisi contro 12 celle di verità,
    # perché EMSR800 aveva mappato 0,3 km².
    true_days = 0
    false_days = 0
    unverifiable = 0
    episodes = 0
    # Per la tabella per cella: una cella non allagata è un falso allarme se
    # almeno un suo giorno di allerta è stato smentito da un passaggio.
    false_cells: set[str] = set()
    unverified_cells: set[str] = set()
    for cell_id, days_alert in tally.alert_days.items():
        flooded_at = tally.truth.get(cell_id)
        passes = observed.get(cell_id, ())
        previous: date | None = None
        for day in sorted(set(days_alert)):
            if previous is None or (day - previous).days > 1:
                episodes += 1
            previous = day
            moment = datetime.combine(day, time(0, 0), tzinfo=UTC)
            deadline = moment + timedelta(hours=lead_max_hours)
            if flooded_at is not None and moment < flooded_at <= deadline:
                true_days += 1
            elif any(moment < when <= deadline for when in passes):
                false_days += 1
                false_cells.add(cell_id)
            else:
                unverifiable += 1
                if flooded_at is None:
                    unverified_cells.add(cell_id)

    hit_rate = hits / len(tally.truth) if tally.truth else 0.0
    verifiable = true_days + false_days
    unverified_cells -= false_cells
    dry_observed = {c for c in observed if c not in tally.truth}
    celle = Scores(
        hits=hits,
        misses=len(tally.truth) - hits,
        false_alarms=len(false_cells),
        correct_negatives=len(dry_observed - false_cells - unverified_cells),
        unobserved_predicted=len(unverified_cells),
        pixel_area_km2=0.0,
    )
    return FloodBacktestMetrics(
        aoi_id=aoi_id,
        mode=mode,
        truth_cells=len(tally.truth),
        days=tally.days,
        cells_scored=cells_scored,
        hits=hits,
        misses=len(tally.truth) - hits,
        alert_episodes=episodes,
        true_days=true_days,
        false_days=false_days,
        unverifiable_days=unverifiable,
        hit_rate=hit_rate,
        far=false_days / verifiable if verifiable else 0.0,
        mean_lead_hours=sum(leads) / len(leads) if leads else 0.0,
        base_rate=(
            tally.truth_alert_days / tally.truth_cell_days if tally.truth_cell_days else 0.0
        ),
        pluvial_driven=tally.pluvial_driven,
        fluvial_driven=tally.fluvial_driven,
        measurable=tally.measurable,
        window_start=window_start,
        celle=celle,
        gated=tally.gated,
    )


# ---------------------------------------------------------------------------
# Vaglio radar delle mappe (#713)
# ---------------------------------------------------------------------------
def prodotti_da_riguardare(verdetti: Sequence[VerdettoBacktest]) -> dict[str, VerdettoBacktest]:
    """``{id maschera: verdetto}`` delle mappe «to check».

    Solo quelle: «not assessable» vuol dire che il confronto non direbbe niente
    (mappa tracciata su Sentinel-1, niente pre-evento, ...), non che la mappa
    sia sospetta, e toglierla butterebbe verità per assenza di prove.
    """
    return {v.mask_id: v for v in verdetti if v.verdict == DA_RIGUARDARE}


def verita_senza(
    per_prodotto: Mapping[str, Mapping[str, datetime]], esclusi: Collection[str]
) -> dict[str, datetime]:
    """``{cell_id: primo event_time}`` dai soli prodotti non esclusi.

    Una cella allagata anche per un'altra mappa resta verità; senza esclusi è
    esattamente ``truth_cells``.
    """
    out: dict[str, datetime] = {}
    for cell_id, prodotti in per_prodotto.items():
        tempi = [t for mask_id, t in prodotti.items() if mask_id not in esclusi]
        if tempi:
            out[cell_id] = min(tempi)
    return out


def passaggi_senza(
    per_maschera: Mapping[str, Sequence[tuple[str, datetime]]], esclusi: Collection[str]
) -> dict[str, list[datetime]]:
    """``{cell_id: [istanti osservati]}`` dalle sole maschere non escluse.

    Senza esclusi è esattamente ``observation_times``.
    """
    out: dict[str, list[datetime]] = {}
    for cell_id, passaggi in per_maschera.items():
        tempi = [t for mask_id, t in passaggi if mask_id not in esclusi]
        if tempi:
            out[cell_id] = tempi
    return out


def restringi(tally: _Tally, truth: Mapping[str, datetime]) -> _Tally:
    """Lo stesso rigioco con una verità ridotta: niente da rivalutare.

    Le allerte non dipendono dalla verità, solo il tasso di base sì, e lo si
    ricompone dai conti per cella. ``truth`` è un sottoinsieme di quella con
    cui ``tally`` è stato fatto, sulla stessa finestra.
    """
    giorni = {c: tally.truth_days_by_cell.get(c, 0) for c in truth}
    allerte = {
        c: tally.truth_alert_by_cell.get(c, 0) for c in truth if c in tally.truth_alert_by_cell
    }
    return replace(
        tally,
        alert_days={c: list(d) for c, d in tally.alert_days.items()},
        truth=dict(truth),
        truth_cell_days=sum(giorni.values()),
        truth_alert_days=sum(allerte.values()),
        truth_days_by_cell=giorni,
        truth_alert_by_cell=allerte,
    )


def verita_confermata(
    truth: Mapping[str, datetime],
    celle_confermate: Mapping[str, Collection[str]],
    prodotti_verita: Mapping[str, Collection[str]],
) -> dict[str, datetime]:
    """La verità ristretta alle celle d'acqua confermata dal radar.

    Una cella conta solo se il radar ha confermato l'acqua di **uno dei
    prodotti che l'hanno messa nella verità**: un fiume confermato nel 2023 non
    fa «solida» l'alluvione del 2024 sulla stessa cella. ``celle_confermate``
    (``{cella: maschere}``) viene solo da ``ems_acqua_confermata`` con
    ``independent``; l'acqua possibile (``candidate``) non c'entra: non è mai
    verità, quindi qui non può diventarlo.
    """
    return {
        c: t
        for c, t in truth.items()
        if set(celle_confermate.get(c, ())) & set(prodotti_verita.get(c, ()))
    }


@dataclass(frozen=True, slots=True)
class Vaglio:
    """Ciò che il report dice del vaglio radar, per un'AOI."""

    #: Tutti i verdetti «to check», con i codici dei flag.
    esclusi: Mapping[str, VerdettoBacktest]
    #: Quelli che toccano questa AOI (poligoni o maschera).
    esclusi_qui: frozenset[str]
    #: Le stesse repliche senza le mappe «to check».
    senza: Sequence[FloodBacktestMetrics]
    #: Per replica: (hit, celle) sulle sole celle confermate.
    confermate: Mapping[str, tuple[int, int]]
    verdetti: int
    #: Prodotti EMS di Limen senza alcun rapporto: restano in entrambe le righe.
    senza_rapporto: int


def righe_vaglio(tutte: Sequence[FloodBacktestMetrics], vaglio: Vaglio) -> list[str]:
    """La sezione del report. Ogni mappa tolta è nominata, con i suoi flag."""
    lines = [
        "## Vaglio radar delle mappe",
        "",
        f"{vaglio.verdetti} mappe hanno un verdetto di `copernicus-ems` (Sentinel-1 "
        f"sulla mappa EMS), {vaglio.senza_rapporto} non ne hanno e restano in "
        "entrambe le righe. Il verdetto è uno **screening, non un giudizio**: «to "
        "check» vuol dire che qualcuno dovrebbe riguardare la mappa, non che sia "
        "sbagliata. Per questo i punteggi sono dati due volte, e nessuna mappa "
        "sparisce dalla prima riga.",
        "",
        "Togliere una mappa vuol dire togliere **sia i suoi poligoni allagati sia la "
        "sua maschera di osservazione**. Togliendo solo i poligoni la maschera "
        "resterebbe a dire «osservato, asciutto» proprio dove quella mappa vedeva "
        "acqua, e le allerte giuste su quell'acqua diventerebbero falsi allarmi. "
        "Una cella allagata o osservata anche da un'altra mappa resta com'è.",
        "",
    ]
    if vaglio.esclusi:
        lines += [
            "| Mappa tolta | Attivazione | In questa AOI | Flag |",
            "|---|---|---|---|",
        ]
        for mask_id, v in sorted(vaglio.esclusi.items()):
            qui = "sì" if mask_id in vaglio.esclusi_qui else "no"
            flag = ", ".join(f"`{c}`" for c in v.flag_codes) or (
                "nessuno" if v.quality_file else "non letti (manca `_quality.json`)"
            )
            lines.append(f"| `{v.product}` | `{v.activation_code}` | {qui} | {flag} |")
        lines.append("")
    else:
        lines += ["Nessuna mappa «to check»: le due righe coincidono.", ""]
    lines += [
        "| Replica | Mappe | Celle di verità | Hit rate | Tasso di base | FAR | CSI |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for etichetta, runs in (("tutte", tutte), ("senza «to check»", vaglio.senza)):
        for run in runs:
            if not run.measurable:
                lines.append(f"| `{run.mode}` | {etichetta} | - | non misurabile | - | - | - |")
                continue
            verifiable = run.true_days + run.false_days
            far = f"{run.far:.0%}" if verifiable else "-"
            lines.append(
                f"| `{run.mode}` | {etichetta} | {run.truth_cells} | {run.hit_rate:.0%} "
                f"| {run.base_rate:.0%} | {far} | {_ratio_cell(run.celle.csi)} |"
            )
    lines.append("")
    for mode, (hits, n) in sorted(vaglio.confermate.items()):
        quota = f"{hits / n:.0%}" if n else "-"
        lines.append(
            f"- `{mode}`: hit rate sulle sole celle d'**acqua confermata** dal radar, "
            f"solo mappe indipendenti: **{quota}** ({hits} su {n})."
        )
    lines += [
        "",
        "L'acqua confermata è quella che mappa e radar vedono entrambi: la verità "
        "più solida, ma solo dove la mappa non è stata tracciata sullo stesso "
        "Sentinel-1 (`independent`), altrimenti l'accordo non prova niente. "
        "L'acqua che il radar vede fuori dalla mappa (`candidate`) **non entra** "
        "in nessuna misura: può essere acqua non mappata come terreno bagnato, e "
        "contarla come allagamento mancato inventerebbe mancati. Una mappa "
        "satellitare resta un limite inferiore.",
        "",
    ]
    return lines


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _ratio_cell(value: float, *, percent: bool = True) -> str:
    """Un rapporto di ``Scores``: ``nan`` quando il denominatore è vuoto."""
    if value != value:
        return "-"
    return f"{value:.0%}" if percent else f"{value:.2f}"


def ramo_fluviale(con_portata: int, nodi: int) -> str:
    """La riga di testa del report sul ramo fluviale (#478)."""
    if con_portata == 0:
        return (
            f"> **Ramo fluviale non misurato**: nessuno dei {nodi} nodi ha una portata "
            "GloFAS. È un confronto del **solo ramo pluviale**; rilanciare quando la "
            "quota di Open-Meteo lo permette (le portate lette restano su disco)."
        )
    return f"Ramo fluviale: portata GloFAS su **{con_portata} nodi su {nodi}**."


def riga_idrometri(nodi: int, soglie: tuple[float, float]) -> str:
    """La riga di testa del report quando il ramo fluviale usa anche gli idrometri."""
    return (
        f"Idrometri Arpae ({idrometri.LICENZA}) su **{nodi} nodi**: il rapporto di "
        "portata è `max(GloFAS, idrometro del giorno prima)`, con la rampa "
        f"dell'idrometro da {soglie[0]:g} a {soglie[1]:g} volte la piena ordinaria "
        "sopra il fondo (#501)."
    )


def _finito(x: float) -> float | None:
    return x if math.isfinite(x) else None


def metriche_report(
    *,
    aoi_id: str,
    start: datetime,
    end: datetime,
    runs: Sequence[FloodBacktestMetrics],
    model_version: str,
) -> dict[str, Any]:
    """Pure: i numeri del report, per replica, senza ricalcolarne nessuno (#870).

    Il laboratorio li legge accanto al report (``.metriche.json``), il planner
    li riceve come prove. Una replica non misurabile ha i tassi a ``None``:
    il dato assente non è un modello che non coglie niente.
    """

    def tasso(run: FloodBacktestMetrics, x: float) -> float | None:
        return _finito(x) if run.measurable else None

    per_modalita: dict[str, dict[str, Any]] = {}
    for run in runs:
        # Due repliche nella stessa modalità (una variante) non si sovrascrivono.
        chiave, n = str(run.mode), 2
        while chiave in per_modalita:
            chiave, n = f"{run.mode}_{n}", n + 1
        per_modalita[chiave] = {
            "misurabile": run.measurable,
            "giorni": run.days,
            "celle": run.cells_scored,
            "celle_vere": run.truth_cells,
            "colti": run.hits,
            "mancati": run.misses,
            "episodi": run.alert_episodes,
            "giorni_veri": run.true_days,
            "giorni_falsi": run.false_days,
            "giorni_non_verificabili": run.unverifiable_days,
            "da_pioggia": run.pluvial_driven,
            "da_portata": run.fluvial_driven,
            "fermate_dal_cancello": run.gated,
            # Senza celle allagate niente hit rate; senza giorni verificabili
            # niente FAR: assenti, non «0 %», come nel report.
            "hit_rate": tasso(run, run.hit_rate) if run.truth_cells else None,
            "far": tasso(run, run.far) if run.true_days + run.false_days else None,
            "base_rate": tasso(run, run.base_rate),
            "anticipo_medio_ore": tasso(run, run.mean_lead_hours),
        }
    return {
        "aoi": aoi_id,
        "inizio": start.isoformat(),
        "fine": end.isoformat(),
        "soglie": model_version,
        "per_modalita": per_modalita,
    }


def _write_report(
    *,
    aoi_id: str,
    start: datetime,
    end: datetime,
    runs: Sequence[FloodBacktestMetrics],
    provenance: dict[str, str],
    activations: Sequence[ActivationSummary],
    thresholds: FloodThresholds,
    nodi_con_portata: tuple[int, int],
    idrometri_nodi: tuple[int, tuple[float, float]] | None = None,
    vaglio: Vaglio | None = None,
    correzioni: PolygonOverlay | None = None,
) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    variante = "_idrometri" if idrometri_nodi is not None else ""
    out = REPORTS_DIR / f"backtest_flood_{aoi_id}_{start.date()}_{end.date()}{variante}.md"

    lines = [
        f"# Backtest alluvione — AOI `{aoi_id}`",
        "",
        f"Finestra: **{start.date()} → {end.date()}**  ",
        f"Generato: {datetime.now(UTC).isoformat(timespec='seconds')}  ",
        f"Soglie: `{thresholds.model_version}` "
        f"({thresholds.pluvial.threshold_mm:.0f}-{thresholds.pluvial.saturation_mm:.0f} mm/"
        f"{thresholds.pluvial.window_hours} h)",
        "",
        ramo_fluviale(*nodi_con_portata),
        "",
        *([riga_idrometri(*idrometri_nodi), ""] if idrometri_nodi is not None else []),
        f"Cancello sotto «Alto»: suscettibilità ≥ "
        f"{thresholds.alerts.min_predisposition:.2f} (`alerts.min_predisposition`), "
        "come negli avvisi spediti.",
        "",
        "## Truth set",
        "",
        f"- Fonte: **{provenance['source']}**",
        f"- Licenza: {provenance['licence']}",
        f"- Credenziali richieste: **{provenance['credentials']}**",
        f"- Geometria: {provenance['geometry']}",
        f"- Copertura: {provenance['coverage_note']}",
        *([f"- Correzioni: {correzioni.describe()}"] if correzioni and correzioni.times else []),
        "",
        f"> **Limite noto.** {provenance['known_limit']}",
        "",
    ]
    if activations:
        lines += [
            "| Attivazione | Data evento | Poligoni | Area allagata (km²) |",
            "|---|---|---:|---:|",
        ]
        for row in activations:
            lines.append(
                f"| `{row.activation_code}` | {row.event_time.date()} "
                f"| {row.polygons} | {row.area_km2:.1f} |"
            )
        lines.append("")

    lines += [
        "## Metriche",
        "",
        "| Replica | Dal | Hit rate | Tasso di base | Rapporto | FAR | Preavviso | "
        "Giorni-cella (veri/falsi/non verif.) | Avvisi |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for run in runs:
        if not run.measurable:
            lines.append(f"| `{run.mode}` | - | non misurabile | - | - | - | - | - | - |")
            continue
        ratio = run.hit_rate / run.base_rate if run.base_rate > 0 else float("inf")
        verifiable = run.true_days + run.false_days
        far_cell = f"{run.far:.0%}" if verifiable else "niente di verificabile"
        lines.append(
            f"| `{run.mode}` | {run.window_start or '-'} "
            f"| {run.hit_rate:.0%} | {run.base_rate:.0%} | "
            f"{ratio:.2f}x | {far_cell} | {run.mean_lead_hours:.0f} h "
            f"| {run.true_days} / {run.false_days} / {run.unverifiable_days} "
            f"| {run.alert_episodes} |"
        )
    lines += [
        "",
        "Le due repliche sono misurate sulla **stessa finestra**, altrimenti "
        "non sarebbero confrontabili: l'archivio delle previsioni emesse "
        "comincia nel febbraio 2024, e senza il taglio `observed` "
        "includerebbe eventi che `issued` non può vedere. Con "
        "`LIMEN_BACKTEST_FLOOD_MODE=observed` da sola la finestra resta "
        "intera e copre tutto il catalogo.",
        "",
        "`issued` è la previsione **come fu emessa** — la skill operativa. "
        "`observed` è la pioggia poi caduta: il tetto con una previsione "
        "perfetta, non un risultato. La distanza fra le due dice se conviene "
        "ritarare le soglie o migliorare il dato in ingresso.",
        "",
        "Il **tasso di base** è la quota di giornate in cui una cella poi "
        "allagata era in allerta comunque: è il metro dell'hit rate, e il "
        "rapporto fra i due è quanto il modello discrimina davvero.",
        "",
        "Il **FAR è per cella-giorno di allerta**: è il carico che un "
        "operatore sopporta davvero, e non ha i bordi sbagliati "
        "dell'episodio — un'allerta accesa per diciotto giorni è un episodio "
        "che comincia il primo, e l'evento del diciassettesimo cadrebbe fuori "
        "dalle sue 72 h.",
        "",
        "**Ambito.** Sono valutate solo le celle allagate e quelle dentro una "
        "maschera di osservazione: una cella che non è né l'una né l'altra "
        "produce solo giorni non verificabili, già fuori da ogni "
        "denominatore, quindi escluderla non cambia nessuna metrica.",
        "",
        "Un giorno di allerta entra nel FAR solo se **qualcuno ha guardato**: dentro "
        "una maschera di osservazione EMS l'assenza di poligono allagato è un "
        '"non allagato" osservato, fuori non è informazione. Gli episodi '
        "*non verificabili* restano contati e fuori dal denominatore, come "
        "`non verificabile` nel protocollo FAR degli alert. Contarli fra i "
        "falsi darebbe un FAR del 100% ogni volta che il satellite ha mappato "
        "una frazione dell'area allertata.",
        "",
    ]
    lines += [
        "### Per cella (CSI)",
        "",
        "| Replica | CSI | POD | FAR per cella | Bias | Hit / mancati / falsi | "
        "Allertate non osservate |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in runs:
        if not run.measurable:
            lines.append(f"| `{run.mode}` | non misurabile | - | - | - | - | - |")
            continue
        c = run.celle
        lines.append(
            f"| `{run.mode}` | {_ratio_cell(c.csi)} | {_ratio_cell(c.pod)} "
            f"| {_ratio_cell(c.far)} | {_ratio_cell(c.bias, percent=False)} "
            f"| {c.hits} / {c.misses} / {c.false_alarms} | {c.unobserved_predicted} |"
        )
    lines += [
        "",
        "La stessa tabella di contingenza con cui `copernicus-ems` misura le "
        "mappe satellitari, ma per **cella** sull'intera finestra: hit e "
        "mancati sono quelli dell'hit rate (il POD coincide), un **falso** è "
        "una cella non allagata con almeno un'allerta smentita da un "
        "passaggio, e le celle allertate che nessun passaggio ha verificato "
        "restano a parte, mai fra i falsi. Il FAR per cella non è quello per "
        "cella-giorno della tabella sopra: conta le celle, non il carico. "
        "Bias > 1 vuol dire più celle allertate che allagate. Il CSI non entra "
        "nel gate §2.5.",
        "",
    ]
    if vaglio is not None:
        lines += righe_vaglio(runs, vaglio)
    gate = thresholds.calibration.backtest if thresholds.calibration else None
    if gate is not None:
        lines += ["### Gate §2.5", ""]
        for run in runs:
            if not run.measurable:
                continue
            verifiable = run.true_days + run.false_days
            checks = [
                (
                    "hit rate",
                    run.hit_rate,
                    gate.hit_rate_min,
                    run.hit_rate >= gate.hit_rate_min if gate.hit_rate_min is not None else None,
                ),
                # Il FAR si giudica solo se c'è un denominatore osservato:
                # senza, "0%" sarebbe un gate superato per assenza di prove.
                (
                    "FAR",
                    run.far,
                    gate.far_max,
                    run.far <= gate.far_max if verifiable and gate.far_max is not None else None,
                ),
                (
                    "preavviso",
                    run.mean_lead_hours,
                    gate.lead_time_hours_min,
                    run.mean_lead_hours >= gate.lead_time_hours_min,
                ),
            ]
            verdicts = ", ".join(
                f"{name} " + ("PASS" if ok else "non valutabile" if ok is None else "FAIL")
                for name, _value, _target, ok in checks
            )
            lines.append(f"- `{run.mode}`: {verdicts}")
        lines.append("")

    for run in runs:
        if run.measurable:
            window = (
                f" (dal {run.window_start})"
                if run.window_start and run.window_start != start.date()
                else ""
            )
            lines.append(
                f"- `{run.mode}`{window}: {run.truth_cells} celle di verità, "
                f"{run.cells_scored} celle valutate su {run.days} giorni, "
                f"{run.hits} hit / {run.misses} mancati; "
                f"{run.alert_episodes} avvisi distinti "
                f"({run.pluvial_driven} da pioggia, {run.fluvial_driven} da portata; "
                f"{run.gated} giornate-cella fermate dal cancello), "
                f"{run.true_days + run.false_days} giorni-cella verificabili "
                f"su {run.true_days + run.false_days + run.unverifiable_days}."
            )
    provenienza.scrivi_report(out, "\n".join(lines))
    gemello_metriche(out).write_text(
        json.dumps(
            metriche_report(
                aoi_id=aoi_id,
                start=start,
                end=end,
                runs=runs,
                model_version=thresholds.model_version,
            ),
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return out


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
def _parse_dt(name: str) -> datetime | None:
    raw = os.getenv(name)
    if not raw:
        return None
    parsed = datetime.fromisoformat(raw)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _parse_level() -> RiskLevel:
    raw = os.getenv(_LEVEL_ENV)
    if not raw:
        return RiskLevel.High
    try:
        return RiskLevel(raw)
    except ValueError:
        log.warning("backtest_flood.bad_level", value=raw)
        return RiskLevel.High


def _modes() -> list[Mode]:
    raw = (os.getenv(_MODE_ENV) or "both").strip().lower()
    if raw == "issued":
        return ["issued"]
    if raw == "observed":
        return ["observed"]
    return ["issued", "observed"]


async def run() -> int:
    thresholds = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(thresholds, FloodThresholds)
    alert_level = _parse_level()
    if replay_path := os.getenv("LIMEN_BACKTEST_FLOOD_HRL_INPUT"):
        from limen.cli.flood_hrl_replay import run_file

        # This deliberately precedes pool setup, migrations and HTTP.
        return run_file(Path(replay_path), thresholds, alert_level)
    node_deg = float(os.getenv(_NODE_ENV, str(_DEFAULT_NODE_DEG)))
    modes = _modes()
    con_arpae = os.getenv(_IDROMETRI_ENV, "").strip().lower() == "arpae"
    soglie_idrometri = _soglie_idrometri()

    try:
        async with lifespan_pool():
            await run_migrations()
            single = os.getenv(_AOI_ENV)
            aois = [single] if single else await _aois_with_events()
            if not aois:
                log.warning(
                    "backtest_flood.no_truth",
                    note="esegui `limen ingest-events --hazard flood`",
                )
                return 0

            # Le date corrette dal registro (#884): senza, la verità è quella di prima.
            correzioni = await polygon_overlay(HazardType.FLOOD)
            activations = await flood_events_repo.activations_summary()
            # Senza verdetti nel database ogni ramo qui sotto resta spento e il
            # backtest è quello di prima.
            verdetti = await ems_verdetti_repo.per_backtest()
            esclusi = prodotti_da_riguardare(verdetti)
            senza_rapporto = (
                len(await ems_verdetti_repo.prodotti_ems() - {v.mask_id for v in verdetti})
                if verdetti
                else 0
            )
            if esclusi:
                log.info(
                    "backtest_flood.mappe_da_riguardare",
                    prodotti={m: list(v.flag_codes) for m, v in esclusi.items()},
                )
            for aoi_id in aois:
                windows = await _event_windows(aoi_id, correzioni)
                forced_start = _parse_dt(_START_ENV)
                forced_end = _parse_dt(_END_ENV)
                if forced_start and forced_end:
                    windows = [(forced_start, forced_end)]
                if not windows:
                    log.warning("backtest_flood.aoi.skipped", aoi_id=aoi_id, reason="nessun evento")
                    continue

                observed = await flood_events_repo.observation_times(aoi_id)
                observed_senza: dict[str, list[datetime]] = {}
                confermate: dict[str, set[str]] = {}
                toccati: set[str] = set()
                if verdetti:
                    per_maschera = await flood_events_repo.observation_times_per_maschera(aoi_id)
                    observed_senza = passaggi_senza(per_maschera, esclusi)
                    toccati.update(m for passaggi in per_maschera.values() for m, _t in passaggi)
                    confermate = await ems_verdetti_repo.celle_confermate(aoi_id)
                span_truth = await flood_events_repo.truth_cells(
                    aoi_id,
                    start=min(w[0] for w in windows),
                    end=max(w[1] for w in windows),
                    overlay=correzioni,
                )
                keep = set(observed) | set(span_truth)
                cells = await _fetch_cells(aoi_id, floor=thresholds.susceptibility.floor, keep=keep)
                if not cells:
                    # Né celle allagate né celle osservate: non c'è niente da
                    # misurare, e un report di zeri sembrerebbe un risultato.
                    log.warning(
                        "backtest_flood.aoi.skipped",
                        aoi_id=aoi_id,
                        reason="nessuna cella verificabile",
                    )
                    continue
                nodes, cell_node = _nodes_from_cells(cells, spacing=node_deg)
                engine = FloodScoringEngine(thresholds)
                quantili_nodo: tuple[tuple[float, ...] | None, ...] = ()
                if os.getenv(_SOGLIE_ENV, "locali") == "locali":
                    trovati = await pioggia_climatologia_repo.per_nodi(nodes)
                    quantili_nodo = tuple(
                        tuple(q) if (q := trovati.get((round(lo, 4), round(la, 4)))) else None
                        for lo, la in nodes
                    )
                span_start = min(w[0] for w in windows)
                span_end = max(w[1] for w in windows)
                # Le portate si leggono qui, una volta, sull'arco di **tutte**
                # le finestre: un intervallo diverso per finestra e' un'altra
                # richiesta da due anni per 135 nodi, e Open-Meteo la respinge.
                portate = await _fetch_discharges(
                    nodes,
                    start=span_start.date()
                    - timedelta(days=thresholds.fluvial.reference_window_days),
                    end=span_end.date() + timedelta(days=3),
                )
                con_portata = sum(1 for serie in portate.values() if serie)
                idro: dict[int, dict[date, float]] = {}
                if con_arpae:
                    idro = await _idrometri_per_nodo(
                        nodes,
                        inizio=span_start.date(),
                        fine=span_end.date(),
                        spacing=node_deg,
                        fluvial=thresholds.fluvial,
                        soglie=soglie_idrometri,
                    )
                if not con_portata:
                    # Come per la pioggia (#184): non un silenzio. Il report
                    # lo dice in testa, e chi legge sa che misura la sola pioggia.
                    log.error("backtest.discharge.empty", aoi_id=aoi_id, nodes=len(nodes))
                log.info(
                    "backtest_flood.aoi.loaded",
                    aoi_id=aoi_id,
                    observed_cells=len(observed),
                    truth_cells=len(span_truth),
                    cells=len(cells),
                    nodes=len(nodes),
                    windows=len(windows),
                    days=sum((w[1].date() - w[0].date()).days + 1 for w in windows),
                )

                # Chiedendo entrambe le repliche si chiede un **confronto**, e
                # un confronto fra finestre diverse non è un confronto:
                # `issued` esiste solo dal febbraio 2024, quindi senza questo
                # taglio `observed` includerebbe il maggio 2023 e uscirebbe
                # *peggio* del previsionale (misurato: 39% contro 77%), che
                # letto sulla stessa riga è un assurdo. Con `_MODE=observed` da
                # sola la finestra resta intera, perché lì la copertura
                # massima è ciò che si vuole.
                clip_all = len(modes) > 1
                runs: list[FloodBacktestMetrics] = []
                runs_senza: list[FloodBacktestMetrics] = []
                # Quali prodotti hanno messo la cella nella verità, con la
                # stessa regola di `tally.truth`: l'ultima finestra vince.
                prodotti_verita: dict[str, set[str]] = {}
                confermate_per_replica: dict[str, tuple[int, int]] = {}
                for mode in modes:
                    tally = _Tally.empty()
                    tally_senza = _Tally.empty()
                    effective_start: date | None = None
                    for lo, hi in windows:
                        # `issued` si misura solo dove l'archivio delle
                        # previsioni emesse esiste. Senza questo taglio, un
                        # evento del maggio 2023 comparirebbe fra i mancati per
                        # assenza di dato e non per un limite del modello —
                        # cioè il backtest mentirebbe nella direzione più
                        # facile da non notare.
                        window_lo = lo
                        if clip_all or mode == "issued":
                            floor_dt = datetime.combine(
                                ISSUED_ARCHIVE_START, time(0, 0), tzinfo=UTC
                            )
                            window_lo = max(lo, floor_dt)
                        if window_lo > hi:
                            continue
                        effective_start = (
                            window_lo.date()
                            if effective_start is None
                            else min(effective_start, window_lo.date())
                        )
                        truth_senza: dict[str, datetime] = {}
                        if verdetti:
                            per_prodotto = await flood_events_repo.truth_cells_per_prodotto(
                                aoi_id, start=window_lo, end=hi, overlay=correzioni
                            )
                            window_truth = verita_senza(per_prodotto, ())
                            truth_senza = verita_senza(per_prodotto, esclusi)
                            toccati.update(m for p in per_prodotto.values() for m in p)
                            prodotti_verita.update({c: set(p) for c, p in per_prodotto.items()})
                        else:
                            window_truth = await flood_events_repo.truth_cells(
                                aoi_id, start=window_lo, end=hi, overlay=correzioni
                            )
                        series = await _fetch_node_series(
                            nodes, start=window_lo.date(), end=hi.date()
                        )
                        if idro:
                            series = con_idrometri(series, idro)
                        finestra = _replay(
                            aoi_id=aoi_id,
                            mode=mode,
                            cells=cells,
                            cell_node=cell_node,
                            series=series,
                            truth=window_truth,
                            start=window_lo,
                            end=hi,
                            alert_level=alert_level,
                            thresholds=thresholds,
                            engine=engine,
                            quantili_nodo=quantili_nodo,
                        )
                        tally.merge(finestra)
                        if verdetti:
                            tally_senza.merge(restringi(finestra, truth_senza))
                    if not tally.measurable:
                        runs.append(_unmeasurable(aoi_id, mode, days=tally.days))
                        if verdetti:
                            runs_senza.append(_unmeasurable(aoi_id, mode, days=tally.days))
                        continue
                    if verdetti:
                        runs_senza.append(
                            _metrics(
                                aoi_id=aoi_id,
                                mode=mode,
                                tally=tally_senza,
                                observed=observed_senza,
                                cells_scored=len(cells),
                                window_start=effective_start,
                                thresholds=thresholds,
                            )
                        )
                        solide = verita_confermata(tally.truth, confermate, prodotti_verita)
                        hit_solide, _ = conta_hit(
                            solide,
                            tally.alert_days,
                            lead_max_hours=float(thresholds.pluvial.window_hours),
                        )
                        confermate_per_replica[mode] = (hit_solide, len(solide))
                    runs.append(
                        _metrics(
                            aoi_id=aoi_id,
                            mode=mode,
                            tally=tally,
                            observed=observed,
                            cells_scored=len(cells),
                            window_start=effective_start,
                            thresholds=thresholds,
                        )
                    )
                report = _write_report(
                    aoi_id=aoi_id,
                    start=span_start,
                    end=span_end,
                    runs=runs,
                    provenance=catalogue_provenance(),
                    activations=activations,
                    thresholds=thresholds,
                    nodi_con_portata=(con_portata, len(nodes)),
                    idrometri_nodi=(len(idro), soglie_idrometri) if con_arpae else None,
                    correzioni=correzioni,
                    vaglio=Vaglio(
                        esclusi=esclusi,
                        esclusi_qui=frozenset(m for m in esclusi if m in toccati),
                        senza=runs_senza,
                        confermate=confermate_per_replica,
                        verdetti=len(verdetti),
                        senza_rapporto=senza_rapporto,
                    )
                    if verdetti
                    else None,
                )
                for metrics in runs:
                    log.info(
                        "backtest_flood.aoi.done",
                        aoi_id=aoi_id,
                        mode=metrics.mode,
                        measurable=metrics.measurable,
                        truth_cells=metrics.truth_cells,
                        hit_rate=round(metrics.hit_rate, 4),
                        base_rate=round(metrics.base_rate, 4),
                        far=round(metrics.far, 4),
                        csi=round(metrics.celle.csi, 4),
                        unverifiable_days=metrics.unverifiable_days,
                        pluvial_driven=metrics.pluvial_driven,
                        fluvial_driven=metrics.fluvial_driven,
                        gated=metrics.gated,
                        mean_lead_hours=round(metrics.mean_lead_hours, 1),
                        report=str(report),
                    )
    finally:
        await SharedHttpClient.aclose()
    return 0


def main() -> int:
    import asyncio

    return asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
