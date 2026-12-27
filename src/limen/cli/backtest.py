"""``limen backtest`` — replay historical events and score §2.5 metrics.

For an AOI + time window:

1. Pull the dated landslide events of ``landslide_events`` whose
   ``event_time`` falls inside the window — ITALICA / e-ITALICA, FraneItalia,
   the regional inventories and the fact check's ``stampa`` rows, filtered by
   ``LIMEN_BACKTEST_SORGENTI`` and ``LIMEN_BACKTEST_PRECISIONE``. These are
   the **truth set** (one positive per cell that hosts a recorded landslide,
   anchored at its first event). Not the IFFI inventory: its open-data
   shapefiles carry no dates, so ``iffi_landslides.occurrence_date`` is
   always empty (#667). The ~28,000 IFFI records that do have a date are
   only in the IdroGEO API (``ispra_idrogeo.dated.dated_landslides``) and are
   not loaded yet.
2. Fetch Open-Meteo historical (ERA5) precipitation for the AOI bbox
   covering ``[start - 48 h, end]`` so the engine sees the antecedent
   rain.
3. For each hour from ``start`` to ``end``, assemble a thin bundle per
   cell (static factors from DB + a rainfall slice up to the
   evaluation time) and call :class:`MultiFactorScoringEngine`.
4. A cell-hour is a **hit** iff the engine flags it ``High`` or
   ``VeryHigh`` within ``lead_time_hours_min`` hours before a recorded
   event in the same cell; **false alarm** if a high score is not
   followed by an event in the same lookahead window; **lead time** is
   the average hours-ahead of the earliest high score before each hit.
5. Write a short Markdown report.

Configuration knobs (env vars, kept off the dispatcher for parity with
``limen calibrate``):

* ``LIMEN_BACKTEST_AOI``         — single AOI id to backtest (default:
  every seeded AOI).
* ``LIMEN_BACKTEST_START`` /
  ``LIMEN_BACKTEST_END``           — ISO datetimes; default Oct 2018
  Southern-Italy storm window.
* ``LIMEN_BACKTEST_HIGH_LEVEL``  — minimum :class:`RiskLevel` to count as
  alert (default ``High``).
* ``LIMEN_BACKTEST_PRECISIONE``  — la precisione di luogo più larga ammessa
  nel truth set, sulla scala di ITALICA (``P0`` < ``P1`` < ``P10`` <
  ``P100``). ``P1`` tiene solo gli eventi localizzati entro ~1 km: su celle
  da 1 km² un evento noto al comune (``P10``) cade sulla cella del
  centroide, che non è quella franata. Vuota = tutti, anche quelli senza
  precisione dichiarata.
* ``LIMEN_BACKTEST_PRECISIONE_DATA`` — la precisione di data più larga ammessa
  (``T1`` all'ora < ``T2`` alla parte del giorno < ``T3`` al giorno). Vuota =
  tutte, anche gli eventi senza precisione dichiarata (#668).
* ``LIMEN_BACKTEST_TOLLERANZA_DATA_ORE`` — per gli eventi senza ora (``T3`` o
  senza precisione, messi a mezzanotte) l'evento può cadere fino a tante ore
  prima o dopo: un'allerta conta se sta fra ``lead_max + tolleranza`` ore prima
  e ``tolleranza`` ore dopo l'istante del catalogo. ``24`` è il ±1 giorno della
  #668. Default 0: il conto di prima.
* ``LIMEN_BACKTEST_SCELTA_EVENTO`` — ``ultimo`` o ``piu_forte``: quale evento di
  pioggia guarda la curva di Caine, al posto di
  ``event_reconstruction.scelta_evento`` del YAML (#675).
* ``LIMEN_BACKTEST_SORGENTI``    — sorgenti ammesse, separate da virgola
  (``IR,NR`` per ITALICA, ``franeitalia`` per FraneItalia 2010-2024,
  ``marche_umbria_2022`` per l'inventario del 15/09/2022,
  ``rer2023`` per l'Emilia-Romagna di maggio 2023 (data convenzionale, T3),
  ``stampa`` per il fact check). Vuota = tutte.
* ``LIMEN_BACKTEST_PIOGGIA``     — ``modello`` (default, la rianalisi
  Open-Meteo) o ``radar``: la pioggia oraria del radar DPC storico
  (IT-DPC-SRI, ``LIMEN_BACKTEST_RADAR_ZARR``) al posto di quella del modello,
  ora per ora dove il radar l'ha misurata. Con ``LIMEN_BACKTEST_ANTECEDENT=
  nodo`` anche la pioggia antecedente per nodo viene dal radar; l'umidità del
  suolo resta del modello, perché il radar non la misura. ``merging`` fa lo
  stesso con l'archivio locale del «Merging» DPC (radar più pluviometri,
  ``limen radar-archive``, cartella ``RADAR_ARCHIVE__CARTELLA``): esiste solo
  da quando lo si archivia, ma è la pioggia che la produzione usa davvero.
  ``pluviometri`` usa i pluviometri ARPA Lombardia (open data CC0, a 10
  minuti dal 1987, #505): ogni nodo prende il pluviometro più vicino entro
  ``LIMEN_BACKTEST_PLUVIOMETRI_KM`` (5); i nodi senza, e i giorni in cui il
  pluviometro non ha misurato, restano sul modello. Ha senso su
  ``it-lombardia`` e su ``it-trentino-alto-adige``, dove legge i pluviometri
  Meteotrentino (CC BY 4.0, a 5 minuti dal 1985; gruppo uv ``pluviometri``):
  solo la provincia di Trento, i nodi dell'Alto Adige restano sul modello.
  ``emessa`` usa la pioggia **come fu prevista** con l'anticipo
  ``LIMEN_BACKTEST_ANTICIPO`` (``24`` default, ``48``, ``72``), dal modello
  ``LIMEN_BACKTEST_MODELLO_EMESSO`` (``ecmwf_ifs025``, quello dell'esercizio):
  l'archivio delle previsioni emesse di Open-Meteo, dal febbraio 2024, cache
  in ``$DATA_ROOT/archivio/openmeteo-emessa`` (#345, C9; dettagli in
  :mod:`limen.cli.pioggia_emessa`).
* ``LIMEN_BACKTEST_LITOLOGIA``   — ``db`` (default, il ``litho_weight`` scritto
  in ``cell_static_factors``) o ``carta``: lo ricalcola in memoria dalla carta
  geolitologica (``LIMEN_GEOLOGICAL_SHAPEFILE``, colonna
  ``LIMEN_GEOLOGICAL_FIELD``) con lo stesso conto del bootstrap, senza
  scrivere. Serve a misurare un cambio della litologia prima di metterlo in
  produzione; una cella che la carta non copre tiene il valore del database,
  come farebbe il bootstrap.
* ``LIMEN_BACKTEST_SOGLIE_REGIONALI`` — ``1``: la curva di Caine regionale
  di ``config/soglie_frane_regionali.yaml`` al posto di quella della
  macroregione, nelle AOI che ne hanno una (#506). Default: le macroregioni.
* ``LIMEN_BACKTEST_CANCELLO_INNESCO`` — ``tetto`` o ``soglia:tetto`` (es.
  ``0.34`` o ``0.2:0.34``): il cancello d'innesco di #656 al posto di quello
  del YAML (nessuno, oggi). Senza pioggia d'innesco sopra ``soglia`` (default
  0), sisma o sensore cinematico, il punteggio non supera ``tetto``. Da
  leggere con ``LIMEN_BACKTEST_HIGH_LEVEL=Moderate``: è il Moderato di fondo
  che il cancello toglie.
* ``LIMEN_BACKTEST_SISMICA``     — ``no`` (default) o ``shakemap``: la componente
  E dalle ShakeMap storiche INGV (#287). Per ogni terremoto della finestra,
  più ``seismic.lookback_days`` prima, con ``M ≥ seismic.min_magnitude``, la
  PGA che la ShakeMap stima al centroide di ogni cella, se supera
  ``seismic.pga_min_g``: lo stesso conto del job ``limen-ingv-sync``, senza
  scrivere niente. ``LIMEN_BACKTEST_SHAKEMAP_CACHE`` è una cartella dove
  tenere le griglie già scaricate, per rigiocare la finestra con e senza E.
* ``LIMEN_BACKTEST_PGA_MIN_G``   — la soglia di E in g al posto di
  ``seismic.pga_min_g``, per il solo backtest: vale sia per le celle scosse sia
  per il motore, e finisce nella configurazione del report. Serve a misurare
  una soglia prima di scriverla nella YAML (0,1 g dal backtest cosismico).
* ``LIMEN_BACKTEST_SOGLIA_SISMICA`` — quanto un terremoto abbassa la soglia di
  pioggia (#441), per il solo backtest: vuota come la YAML, ``no`` senza,
  ``riduzione_max,memoria_giorni`` (es. ``0.5,365``) con quei valori, e i
  terremoti letti per ``3·memoria`` giorni prima della finestra.
* ``LIMEN_BACKTEST_CLIMA``       — il file di ``limen rain-accumulation-climatology``. Con un
  blocco ``cumulata`` in ``landslide.yaml`` dà a ogni cella il riferimento del
  suo nodo, e l'innesco diventa la cumulata relativa (#243). Senza il file, o
  senza l'AOI nel file, le celle hanno il riferimento del database
  (``pioggia_riferimento_mm``, come lo sweep), e senza quello restano su Caine.
* ``LIMEN_BACKTEST_DURATE``      — durate più lunghe dell'innesco cumulata,
  in ore separate da virgole (``48,72``), al posto di ``cumulata.durate_lunghe``
  del YAML (#712): ognuna divisa per il riferimento della stessa durata al nodo,
  dal file di ``LIMEN_BACKTEST_CLIMA`` (``limen rain-accumulation-climatology`` con
  ``LIMEN_RAIN_ACC_DURATIONS``), e l'innesco è il massimo. Una durata che il file non
  ha per l'AOI non conta (warning ``backtest.clima_durata_mancante``).
* ``LIMEN_BACKTEST_API_RIFERIMENTO`` — ``nazionale`` (default, come lo
  sweep) o ``nodo``: la pioggia antecedente si legge contro media e deviazione del
  nodo della cella nel mese, dal file di ``LIMEN_BACKTEST_CLIMA`` (#357).
  Un'AOI che non è nel file ferma il backtest invece di misurarla col
  nazionale.
* ``LIMEN_BACKTEST_CHALLENGER``    — una versione del modello frane registrata in
  MLflow (#483). Dopo la V1, ogni AOI si rigioca con lo sfidante sugli stessi
  eventi e la stessa pioggia, in allerta **allo stesso tasso di celle-ora della
  V1** (un report `_sfidante.md` accanto). Alla fine hit rate, falsi allarmi e
  anticipo dello sfidante, sommati sulle AOI, decidono la metà del gate di
  promozione che la validazione incrociata non può misurare, e il tag
  ``promoted`` sul run. Lo stage non si sposta: resta un comando dell'operatore.
* ``LIMEN_BACKTEST_ENGINE``      — ``regional``: dopo la V1, ogni AOI si rigioca
  anche con lo sfidante dei parametri per regione (#828,
  ``config/hazards/regional/landslide.yaml``), sugli stessi eventi e la stessa
  pioggia, in allerta per classe come la V1 (le classi sono le stesse). Un
  report ``_regional.md`` accanto, e con ``LIMEN_BACKTEST_SERIE`` la sua serie
  con l'etichetta ``regional`` per ``limen benchmark``. Misura soltanto.
  Default vuoto: solo la V1.
* ``LIMEN_BACKTEST_SERIE``       — un'etichetta (``V1``, ``cancello-0.3``…): ogni AOI
  scrive anche la sua serie comune-giorno, il massimo del giorno italiano per
  comune, in ``serie_landslide_<aoi>_<inizio>_<fine>_<etichetta>.csv.gz``. È
  l'ingresso di ``limen benchmark`` (#826); lo sfidante ML usa il suo nome.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, MutableSequence, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from zoneinfo import ZoneInfo

from limen_core.verification import cutoff_at_most, cutoff_for_share
from pydantic import ValidationError

from limen.cli import provenienza
from limen.cli.clima_pioggia import (
    Mensile,
    durate_da_env,
    riferimenti_aoi,
    riferimenti_api,
    riferimenti_durata,
)
from limen.cli.clima_pioggia import leggi as leggi_clima
from limen.config.percorsi import radice_dati
from limen.core.benchmark import serie_csv_gz, serie_da_orario
from limen.core.event_corrections import (
    RELOCATED_GEOGRAPHIC_ACCURACY,
    EventCell,
    overlay_event_cells,
)
from limen.core.logging import get_logger
from limen.core.models.risk import (
    CellFeatureBundle,
    ComponentBreakdown,
    DynamicInputs,
    RainfallSample,
    RainfallSeries,
    RiskLevel,
    SeismicHistoryEvent,
    StaticFactors,
)
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import (
    CancelloInnescoBlock,
    CumulataBlock,
    MetricaComuni,
    RegionalThresholds,
    SeismicBlock,
    SogliaPioggiaSismica,
    load_regional_thresholds,
)
from limen.data.db import acquire, lifespan_pool
from limen.data.migrate import run_migrations
from limen.data.repos.aoi_repo import get_aoi, list_aoi_ids
from limen.data.repos.catalogo_verita_repo import LandslideOverlay, landslide_overlay
from limen.data.repos.cell_static_factors_repo import fattori_aoi
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import OpenMeteoHttpClient
from limen.integrations.openmeteo.dtos import WeatherSample
from limen.integrations.openmeteo.grid import build_rain_nodes, nearest_node
from limen.ml.promozione import EsitoBacktest, registra_esito, unisci

if TYPE_CHECKING:
    from limen.integrations.dpc.merging_archive import MergingArchive
    from limen.integrations.dpc.sri_archive import SriArchive

log = get_logger(__name__)

#: Dove finisce il report. Configurabile con `LIMEN_REPORTS_DIR` perche'
#: dentro un container la directory di lavoro non e' scrivibile.
REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
# Sotto la radice dati, dove lo scarica `dpc-radar init --history` (#302).
#: Lo store IT-DPC-SRI dove lo mette `dpc-radar init --history`.
_RADAR_ZARR = Path("dpc-radar/it_dpc_sri")
# March 2009 Southern-Italy storm — 23 ITALICA events in Puglia/Basilicata
# cluster on the 7th, so the default window has a real truth set.
_DEFAULT_START = datetime(2009, 3, 4, 0, 0, tzinfo=UTC)
_DEFAULT_END = datetime(2009, 3, 10, 0, 0, tzinfo=UTC)

# Rainfall sampling grid step in degrees. Default 0.1° (~11 km) to exploit
# CERRA's 5.5 km resolution; ERA5 (~28 km) would warrant a coarser 0.25°.
_RAIN_NODE_DEG = 0.1
# Archive reanalysis for the antecedent rainfall. CERRA (5.5 km) resolves the
# localized triggering rain better than ERA5 (~28 km), but the self-hosted
# Open-Meteo instance (#142) does not serve it: it answers with every value
# null, which the parser reads as 0 mm. On 7 October 2026 that silently
# measured the landslide engine on a dry November 2019 in Liguria — the month
# of the 23-24 November floods. The default is the archive's own model;
# `LIMEN_BACKTEST_RAIN_MODEL=cerra` stays available where CERRA is served.
_DEFAULT_RAIN_MODEL = ""
# Nodes fetched per archive request. Every `WeatherSample` of a batch lives
# only until the batch is compacted into `SerieNodo`: a year of Lombardia
# (~600 nodes) held whole was over 8 GB, the size of the host's Docker VM.
_LOTTO_NODI = 25
# Warning horizon: an alert this many hours (or fewer) before the event counts
# as a hit. Generous by design — antecedent-driven landslides warn days ahead.
_DEFAULT_LEAD_MAX_HOURS = 120.0
#: Scala di precisione di luogo di ITALICA, dalla più stretta alla più larga.
_ROMA = ZoneInfo("Europe/Rome")
PRECISIONI_LUOGO = ("P0", "P1", "P10", "P100")
#: Scala di precisione di data di ITALICA: all'ora, alla parte del giorno, al giorno.
PRECISIONI_DATA = ("T1", "T2", "T3")
#: Le date che il catalogo dà senza ora (messe a mezzanotte).
_SENZA_ORA = (None, "T3")
SCELTE_EVENTO = ("ultimo", "piu_forte")
_ALERT_LEVELS_ORDERED = (
    RiskLevel.None_,
    RiskLevel.Low,
    RiskLevel.Moderate,
    RiskLevel.High,
    RiskLevel.VeryHigh,
)


@dataclass(frozen=True, slots=True)
class _BacktestMetrics:
    aoi_id: str
    truth_events: int
    alerts_total: int
    hits: int
    false_alarms: int
    misses: int
    hit_rate: float
    far: float
    mean_lead_hours: float
    report_path: Path
    celle: int = 0
    celle_ore: int = 0

    def esito(self) -> EsitoBacktest:
        return EsitoBacktest(
            eventi=self.truth_events,
            colti=self.hits,
            falsi_allarmi=self.false_alarms,
            anticipo_medio_ore=self.mean_lead_hours,
            celle=self.celle,
            celle_ore=self.celle_ore,
            celle_ore_in_allerta=self.alerts_total,
        )


# ---------------------------------------------------------------------------
# Data fetchers
# ---------------------------------------------------------------------------
_TRUTH_SQL = """
            SELECT g.id AS cell_id, MIN(e.event_time) AS first_event,
                   (array_agg(e.temporal_accuracy ORDER BY e.event_time))[1] AS precisione_data
            FROM landslide_events e
            JOIN grid_cells g
              ON ST_Intersects(g.geom, e.geom)
            WHERE g.aoi_id = $1
              AND e.event_time >= $2
              AND e.event_time <= $3
              AND ($4::text[] IS NULL OR e.geographic_accuracy = ANY($4))
              AND ($5::text[] IS NULL OR e.source = ANY($5))
              AND ($6::text[] IS NULL OR e.temporal_accuracy = ANY($6))
            GROUP BY g.id
            """

# Le righe evento-cella, per applicare le correzioni prima di aggregare: le
# righe toccate ($7) si leggono anche fuori finestra e fuori AOI, perché una
# data o un comune corretti possono portarle dentro. La precisione di luogo delle
# righe toccate si filtra dopo, su quella corretta (un evento spostato di comune
# vale ``RELOCATED_GEOGRAPHIC_ACCURACY``).
_TRUTH_ROWS_SQL = """
            SELECT e.id AS event_id, g.id AS cell_id, g.aoi_id, e.event_time,
                   e.temporal_accuracy, e.geographic_accuracy
            FROM landslide_events e
            JOIN grid_cells g
              ON ST_Intersects(g.geom, e.geom)
            WHERE (g.aoi_id = $1 OR e.id = ANY($7::text[]))
              AND ((e.event_time >= $2 AND e.event_time <= $3) OR e.id = ANY($7::text[]))
              AND ($4::text[] IS NULL OR e.geographic_accuracy = ANY($4)
                   OR e.id = ANY($7::text[]))
              AND ($5::text[] IS NULL OR e.source = ANY($5))
              AND ($6::text[] IS NULL OR e.temporal_accuracy = ANY($6))
            ORDER BY e.event_time, e.id, g.id
            """


def truth_from_event_cells(
    rows: Sequence[EventCell], aoi_id: str, *, start: datetime, end: datetime
) -> tuple[dict[str, datetime], set[str]]:
    """Pure: l'aggregazione di :data:`_TRUTH_SQL` sulle righe già corrette.

    Il primo evento per cella nella finestra e nell'AOI è l'ancora; la cella è
    «senza ora» se quel primo evento non ha l'ora (``T3`` o non dichiarata)."""
    first: dict[str, EventCell] = {}
    for r in rows:
        if r.aoi_id != aoi_id or not start <= r.occurred_at <= end:
            continue
        cur = first.get(r.cell_id)
        if cur is None or (r.occurred_at, r.event_id) < (cur.occurred_at, cur.event_id):
            first[r.cell_id] = r
    return (
        {c: r.occurred_at for c, r in first.items()},
        {c for c, r in first.items() if r.temporal_accuracy in _SENZA_ORA},
    )


async def _fetch_truth_events(
    aoi_id: str,
    *,
    start: datetime,
    end: datetime,
    precisioni: list[str] | None = None,
    sorgenti: list[str] | None = None,
    precisioni_data: list[str] | None = None,
    overlay: LandslideOverlay | None = None,
) -> tuple[dict[str, datetime], set[str]]:
    """Return ``{cell_id: first_event_time}`` from the dated landslide-event
    catalogue (ITALICA / e-ITALICA, plus the fact check's ``stampa`` rows) for
    events in ``[start, end]`` inside ``aoi_id``, and the cells whose first
    event has no hour (``T3`` or undeclared). Times are UTC; the earliest
    event per cell is the anchor. ``None`` on a filter means no filter.

    ``overlay``: le correzioni di ``event_corrections`` (data, comune,
    doppione), applicate alle righe prima di aggregare. Vuoto o assente, la
    query è quella di sempre."""
    args = (aoi_id, start, end, precisioni, sorgenti, precisioni_data)
    if overlay is None or not overlay.overlays:
        async with acquire() as conn:
            rows = await conn.fetch(_TRUTH_SQL, *args)
        return (
            {str(r["cell_id"]): r["first_event"] for r in rows},
            {str(r["cell_id"]) for r in rows if r["precisione_data"] in _SENZA_ORA},
        )
    async with acquire() as conn:
        raw = await conn.fetch(_TRUTH_ROWS_SQL, *args, overlay.touched)
    cells = [
        EventCell(
            event_id=str(r["event_id"]),
            cell_id=str(r["cell_id"]),
            aoi_id=str(r["aoi_id"]),
            occurred_at=r["event_time"],
            temporal_accuracy=r["temporal_accuracy"],
        )
        for r in raw
    ]
    corrected = overlay_event_cells(cells, overlay.overlays, overlay.relocated)
    if precisioni is not None:
        accuracy = {str(r["event_id"]): r["geographic_accuracy"] for r in raw}
        corrected = [
            c
            for c in corrected
            if effective_accuracy(c.event_id, accuracy.get(c.event_id), overlay) in precisioni
        ]
    return truth_from_event_cells(corrected, aoi_id, start=start, end=end)


def effective_accuracy(
    event_id: str, accuracy: str | None, overlay: LandslideOverlay
) -> str | None:
    """Pure: la precisione di luogo di una riga attraverso le correzioni, la
    stessa della vista di ``catalogo_verita_repo.overlaid``: un evento spostato
    di comune è noto al comune, non al punto."""
    ov = overlay.overlays.get(event_id)
    if ov is not None and ov.istat is not None:
        return RELOCATED_GEOGRAPHIC_ACCURACY
    return accuracy


# ---------------------------------------------------------------------------
# Bundle assembly + metrics
# ---------------------------------------------------------------------------
async def con_litologia_della_carta(
    aoi_id: str, cells: list[tuple[StaticFactors, float, float]]
) -> list[tuple[StaticFactors, float, float]]:
    """Le celle con il ``litho_weight`` ricalcolato dalla carta, in memoria."""
    from limen.integrations.geological.sync_job import litho_weights_for_aoi

    pesi = await litho_weights_for_aoi(aoi_id)
    log.info("backtest.litologia_carta", aoi_id=aoi_id, celle=len(cells), dalla_carta=len(pesi))
    return [
        (
            sf.model_copy(update={"litho_weight": pesi[sf.cell_id]}) if sf.cell_id in pesi else sf,
            lon,
            lat,
        )
        for sf, lon, lat in cells
    ]


def con_riferimento(
    cells: list[tuple[StaticFactors, float, float]],
    riferimenti: list[tuple[float, float, float | None]],
) -> list[tuple[StaticFactors, float, float]]:
    """Ogni cella con il riferimento di pioggia del nodo più vicino."""
    nodi = [(lon, lat) for lon, lat, _ in riferimenti]
    return [
        (
            sf.model_copy(
                update={"pioggia_riferimento_mm": riferimenti[nearest_node(lon, lat, nodi)][2]}
            ),
            lon,
            lat,
        )
        for sf, lon, lat in cells
    ]


def api_per_cella(
    cells: list[tuple[StaticFactors, float, float]],
    riferimenti: list[tuple[float, float, Mensile]],
) -> list[Mensile]:
    """Ogni cella con media e deviazione mensili della pioggia antecedente del nodo più vicino."""
    nodi = [(lon, lat) for lon, lat, _ in riferimenti]
    return [riferimenti[nearest_node(lon, lat, nodi)][2] for _, lon, lat in cells]


def radar_ha_misurato(ore: dict[datetime, list[float | None]]) -> bool:
    """Vero se l'archivio radar ha misurato almeno un'ora in almeno un nodo."""
    return any(mm is not None for valori in ore.values() for mm in valori)


def con_riferimento_lungo(
    cells: list[tuple[StaticFactors, float, float]],
    durata: int,
    riferimenti: list[tuple[float, float, float | None]],
) -> list[tuple[StaticFactors, float, float]]:
    """Ogni cella con il riferimento di ``durata`` ore del nodo più vicino."""
    nodi = [(lon, lat) for lon, lat, _ in riferimenti]
    out: list[tuple[StaticFactors, float, float]] = []
    for sf, lon, lat in cells:
        mm = riferimenti[nearest_node(lon, lat, nodi)][2]
        lunghe = dict(sf.pioggia_riferimento_lunghe_mm)
        if mm is not None:
            lunghe[durata] = mm
        out.append((sf.model_copy(update={"pioggia_riferimento_lunghe_mm": lunghe}), lon, lat))
    return out


def _level_at_least(level: RiskLevel, threshold: RiskLevel) -> bool:
    return _ALERT_LEVELS_ORDERED.index(level) >= _ALERT_LEVELS_ORDERED.index(threshold)


def _hourly_window(start: datetime, end: datetime) -> list[datetime]:
    out: list[datetime] = []
    t = start
    while t <= end:
        out.append(t)
        t += timedelta(hours=1)
    return out


@dataclass(frozen=True, slots=True)
class SerieNodo:
    """La pioggia oraria di un nodo, compatta (#826).

    Un `RainfallSample` per ora e per nodo pesava quasi un kilobyte: la
    Lombardia di un anno non entrava nella VM Docker da 8 GB e la corsa veniva
    uccisa. Qui un double per ora (NaN = ora non misurata); ``ore`` è
    crescente e condivisa fra i nodi che hanno le stesse. Una finestra si
    trova per bisezione, non scorrendo la serie intera a ogni ora.
    """

    ore: tuple[datetime, ...]
    mm: array[float]

    def finestra(self, da: datetime, a: datetime) -> tuple[RainfallSample, ...]:
        """I campioni con ``da <= timestamp <= a``."""
        i, j = bisect_left(self.ore, da), bisect_right(self.ore, a)
        return tuple(
            RainfallSample(
                timestamp=self.ore[k],
                precipitation_mm=None if math.isnan(self.mm[k]) else self.mm[k],
            )
            for k in range(i, j)
        )


def compatta(
    grezzo: Sequence[Sequence[WeatherSample | RainfallSample]],
    ore_note: tuple[datetime, ...] | None = None,
) -> list[SerieNodo]:
    """Una `SerieNodo` per serie; ``ore_note`` sono le ore da riusare se uguali."""
    out: list[SerieNodo] = []
    for campioni in grezzo:
        ore = tuple(c.timestamp for c in campioni)
        if ore == ore_note:
            ore = ore_note
        ore_note = ore
        mm = array(
            "d",
            (math.nan if c.precipitation_mm is None else c.precipitation_mm for c in campioni),
        )
        out.append(SerieNodo(ore=ore, mm=mm))
    return out


def _synthesise_rainfall(
    *,
    samples: SerieNodo,
    as_of: datetime,
    window_hours: int = 48,
) -> RainfallSeries:
    """Slice the master rainfall series up to ``as_of`` (last ``window_hours``)."""
    return RainfallSeries(samples=samples.finestra(as_of - timedelta(hours=window_hours), as_of))


@dataclass(frozen=True, slots=True)
class Antecedenti:
    """Pioggia dei giorni prima e umidità del suolo, da una serie oraria.

    Le stesse due grandezze che lo sweep operativo passa al motore
    (`MeteoFetchExecutor`): la somma della pioggia giornaliera sugli ultimi
    ``api_days`` giorni fino al giorno di valutazione compreso, e la media
    dell'umidità 0-7 cm sulle ``soil_hours`` ore prima. Senza, il backtest le
    lasciava al valore neutro 0,5 — il 55 % della componente pioggia fermo
    proprio dove la produzione lo muove (#122).
    """

    pioggia_giorno: dict[date, float]
    umidita: list[tuple[datetime, float]]
    api_days: int = 30
    soil_hours: int = 48

    @classmethod
    def da_serie(cls, campioni: list[WeatherSample], **kw: int) -> Antecedenti:
        giorni: dict[date, float] = {}
        for c in campioni:
            # Un'ora non misurata (#857) non aggiunge nulla, come quando valeva 0,0.
            mm = c.precipitation_mm or 0.0
            giorni[c.timestamp.date()] = giorni.get(c.timestamp.date(), 0.0) + mm
        umidita = sorted(
            (c.timestamp, c.soil_moisture_0_7_cm)
            for c in campioni
            if c.soil_moisture_0_7_cm is not None
        )
        return cls(pioggia_giorno=giorni, umidita=umidita, **kw)

    def api(self, t: datetime) -> float | None:
        giorni = [t.date() - timedelta(days=d) for d in range(self.api_days)]
        if not any(g in self.pioggia_giorno for g in giorni):
            return None
        return sum(self.pioggia_giorno.get(g, 0.0) for g in giorni)

    def suolo(self, t: datetime) -> float | None:
        da = t - timedelta(hours=self.soil_hours)
        valori = [v for ts, v in self.umidita if da <= ts <= t]
        return sum(valori) / len(valori) if valori else None


def _match_truth(
    alert_times: dict[str, list[datetime]],
    truth: dict[str, datetime],
    *,
    lead_max_hours: float,
    tolleranza: Mapping[str, float] | None = None,
) -> tuple[int, int, list[float]]:
    """Hit, mancate e preavvisi, confrontando allerte ed eventi.

    Un hit e' **un'allerta qualunque** nelle ore che precedono l'evento, non
    la prima allerta della finestra. La versione precedente guardava solo la
    piu' antica: con una soglia permissiva quasi ogni cella si accende il
    primo giorno, e una cella che al momento della frana era in allerta da
    giorni risultava *mancata* perche' il suo primo allarme cadeva fuori
    dall'orizzonte. Misurato in Liguria a `Moderate`: il 72% delle ore-cella
    era in allerta e il backtest dichiarava 118 mancate su 131.

    Il preavviso riportato e' quello dell'allerta piu' precoce **ancora dentro
    l'orizzonte**: il tempo che un operatore ha avuto davvero.

    ``tolleranza`` dà, per le celle il cui evento non ha un'ora, di quante ore
    l'istante del catalogo può sbagliare, prima o dopo (#668): la finestra si
    allarga di tanto ai due capi, e il preavviso non scende sotto zero.
    """
    hits = 0
    misses = 0
    leads: list[float] = []
    for cell_id, event_time in truth.items():
        tol = (tolleranza or {}).get(cell_id, 0.0)
        dentro = [
            t
            for t in alert_times.get(cell_id, ())
            if -tol < (event_time - t).total_seconds() / 3600.0 <= lead_max_hours + tol
        ]
        if not dentro:
            misses += 1
            continue
        hits += 1
        leads.append(max(0.0, (event_time - min(dentro)).total_seconds() / 3600.0))
    return hits, misses, leads


def _soglia_a_carico(valori: list[float], carico: float) -> tuple[float, float]:
    """La soglia che accende la quota ``carico`` di ``valori``, e la quota che
    accende davvero (a pari merito può superarla; lo zero non si accende).

    È ``limen_core.verification.cutoff_for_share``, con le stesse risposte.
    """
    return cutoff_for_share(valori, carico)


@dataclass(frozen=True, slots=True)
class PerComune:
    """Il metro dell'epica #345 sul backtest (#352)."""

    eventi: int
    colti_classe: int
    carico_classe: float
    soglia_carico: float
    colti_carico: int
    carico_effettivo: float
    mancati: tuple[Mancato, ...] = ()


@dataclass(slots=True)
class DiagnosiComune:
    """Perché un comune è (o non è) salito, ora per ora (#712).

    ``innesco`` è il massimo fra le celle del comune del termine d'innesco che
    entra in M (la cumulata relativa o Caine); ``s`` e ``m`` sono quelli della
    cella col punteggio più alto in quell'ora. ``senza_riferimento``: nessuna
    cella del comune ha il riferimento di pioggia, quindi niente cancello.
    """

    innesco: MutableSequence[float]
    s: MutableSequence[float]
    m: MutableSequence[float]
    senza_riferimento: bool = True


@dataclass(frozen=True, slots=True)
class Mancato:
    """Un comune con una frana sotto Moderato in tutta la finestra, e perché."""

    comune: str
    evento: datetime
    punteggio: float
    s: float
    m: float
    innesco: float
    causa: str


#: Sotto questo innesco la finestra è asciutta: la frana è arrivata senza la
#: pioggia che il motore legge (neve, frana lenta, pioggia mancata dal modello).
_INNESCO_ASCIUTTO = 0.05


def causa_mancato(innesco: float, *, senza_riferimento: bool, cancello_soglia: float | None) -> str:
    if innesco < _INNESCO_ASCIUTTO:
        return "pioggia assente"
    if senza_riferimento or cancello_soglia is None:
        return "punteggio basso (senza cancello)"
    if innesco <= cancello_soglia:
        return "cancello chiuso"
    return "cancello aperto, punteggio basso"


def per_comune(
    orario: Mapping[str, Sequence[float]],
    ore: list[datetime],
    verita: dict[str, datetime],
    *,
    soglia_classe: float,
    finestra_ore: float,
    carico: float,
    tolleranza: Mapping[str, float] | None = None,
    diagnosi: Mapping[str, DiagnosiComune] | None = None,
    cancello_soglia: float | None = None,
) -> PerComune:
    """Eventi colti e carico per comune.

    ``orario`` è, per comune, il punteggio massimo fra le sue celle a ogni ora
    di ``ore``; ``verita`` l'ora del primo evento per comune. Un evento è
    colto se il comune è sopra soglia in un'ora qualunque delle
    ``finestra_ore`` prima; il carico conta i comuni-giorno, col giorno in
    ora italiana come lo legge chi riceve l'allerta.
    """
    giorni: dict[date, list[int]] = {}
    for h, t in enumerate(ore):
        giorni.setdefault(t.astimezone(_ROMA).date(), []).append(h)
    massimi = [max(serie[h] for h in idx) for serie in orario.values() for idx in giorni.values()]

    tol = tolleranza or {}

    def quota(soglia: float) -> float:
        return sum(x >= soglia for x in massimi) / len(massimi) if massimi else 0.0

    def prima(c: str, evento: datetime) -> list[int]:
        return [
            h
            for h, t in enumerate(ore)
            if -tol.get(c, 0.0)
            < (evento - t).total_seconds() / 3600.0
            <= finestra_ore + tol.get(c, 0.0)
        ]

    def colti(soglia: float) -> int:
        return sum(
            any(orario[c][h] >= soglia for h in prima(c, evento))
            for c, evento in verita.items()
            if c in orario
        )

    mancati: list[Mancato] = []
    for c, evento in sorted(verita.items(), key=lambda kv: (kv[1], kv[0])):
        d = (diagnosi or {}).get(c)
        idx = prima(c, evento) if c in orario else []
        if d is None or not idx or max(orario[c][h] for h in idx) >= soglia_classe:
            continue
        h_max = max(idx, key=lambda h: orario[c][h])
        innesco = max(d.innesco[h] for h in idx)
        mancati.append(
            Mancato(
                comune=c,
                evento=evento,
                punteggio=orario[c][h_max],
                s=d.s[h_max],
                m=d.m[h_max],
                innesco=innesco,
                causa=causa_mancato(
                    innesco,
                    senza_riferimento=d.senza_riferimento,
                    cancello_soglia=cancello_soglia,
                ),
            )
        )

    # Al più il carico, mai di più (#483): a pari merito sul tetto del cancello
    # (0,34) la soglia «per quota» accendeva l'89,6 % dei comuni-giorno in
    # Liguria (C9, 5/12/2026), e la riga non diceva niente del 10 %.
    soglia = cutoff_at_most([massimi], carico)
    effettivo = quota(soglia)
    return PerComune(
        eventi=len(verita),
        colti_classe=colti(soglia_classe),
        carico_classe=quota(soglia_classe),
        soglia_carico=soglia,
        colti_carico=colti(soglia),
        carico_effettivo=effettivo,
        mancati=tuple(mancati),
    )


def colte_a_carico(
    punteggi_max: list[float],
    punteggi_verita: dict[str, list[tuple[datetime, float]]],
    truth: dict[str, datetime],
    *,
    carico: float,
    lead_max_hours: float,
    tolleranza: Mapping[str, float] | None = None,
) -> tuple[float, float, int]:
    """Soglia, carico effettivo e frane colte con ``carico`` delle celle in allerta.

    Il gate a parità di carico (#243): due varianti si confrontano sulle frane
    che colgono accendendo la stessa quota di celle, scelta sul punteggio
    massimo di ogni cella nella finestra. Contare le colte alla soglia di
    classe premia la variante che accende di più: sulle dodici finestre della
    #122 la saturazione 1,5 raddoppiava le colte e quadruplicava il carico.
    A pari merito il carico effettivo può superare quello chiesto; le celle
    con punteggio zero non si accendono mai.
    """
    soglia, effettivo = _soglia_a_carico(punteggi_max, carico)
    sopra = {c: [t for t, x in serie if x >= soglia] for c, serie in punteggi_verita.items()}
    hits, _, _ = _match_truth(sopra, truth, lead_max_hours=lead_max_hours, tolleranza=tolleranza)
    return soglia, effettivo, hits


def _innesco(bd: ComponentBreakdown, cumulata: CumulataBlock | None) -> float:
    """Il termine d'innesco che entra in M, come lo sceglie il motore."""
    mt = bd.meteo_terms
    if mt.cumulata_norm is None or cumulata is None:
        return mt.caine_norm
    if cumulata.modo == "sostituisce":
        return mt.cumulata_norm
    return max(mt.caine_norm, mt.cumulata_norm)


def _evaluate(
    *,
    aoi_id: str,
    cells: list[tuple[StaticFactors, float, float]],
    nodes: list[tuple[float, float]],
    node_rainfall: Sequence[SerieNodo],
    truth: dict[str, datetime],
    start: datetime,
    end: datetime,
    alert_level: RiskLevel,
    lead_max_hours: float,
    antecedenti: list[Antecedenti | None] | None = None,
    configurazione: str = "tutto il catalogo",
    scosse: dict[str, tuple[SeismicHistoryEvent, ...]] | None = None,
    cella_comune: dict[str, tuple[str, ...]] | None = None,
    api_riferimento: list[Mensile] | None = None,
    thresholds: RegionalThresholds | None = None,
    engine: ScoringEngine[Any] | None = None,
    carico: float | None = None,
    motore: str = "V1",
    tolleranza: Mapping[str, float] | None = None,
) -> _BacktestMetrics:
    """``antecedenti`` è allineato ai nodi (modalità `nodo`) o lungo 1 (modalità
    `regione`, un valore per tutta l'area come in produzione); ``None`` lascia
    pioggia antecedente e umidità al valore neutro, come prima.

    ``engine`` sostituisce la V1 (lo sfidante ML, #483). Con ``carico`` la
    cella-ora è in allerta quando il punteggio sta nella quota ``carico`` più
    alta della finestra, non quando la classe raggiunge ``alert_level``: una
    probabilità calibrata e un indice non hanno le stesse classi, e allo stesso
    tasso di allerta il confronto fra i due motori è sugli esiti."""
    thresholds = thresholds or load_regional_thresholds()
    engine = engine or MultiFactorScoringEngine(thresholds)
    per_ora: list[array[float]] = []
    hours = _hourly_window(start, end)

    # Assign each cell to its nearest rainfall node once.
    cell_node = [nearest_node(lon, lat, nodes) for _, lon, lat in cells]

    # Gli istanti di allerta delle sole celle di verita': per decidere un hit
    # serve sapere se la cella era in allerta **nelle ore prima dell'evento**,
    # non se lo era stata una volta a inizio finestra.
    alert_times: dict[str, list[datetime]] = {cell_id: [] for cell_id in truth}
    punteggi_verita: dict[str, list[tuple[datetime, float]]] = {cell_id: [] for cell_id in truth}
    punteggi_max = [0.0] * len(cells)
    alerted_cells: set[str] = set()
    alerts_total = 0
    gate = thresholds.calibration.backtest
    metro_comuni = gate.comuni if cella_comune else None
    comune_di = [(cella_comune or {}).get(sf.cell_id, ()) for sf, _, _ in cells]
    # `array("d")`, non liste: un float Python per comune e per ora erano
    # oltre 1,5 GB sulla Lombardia di un anno (#826). Stessi double, stessi esiti.
    zeri = array("d", bytes(8 * len(hours)))
    orario: dict[str, array[float]] = (
        {c: array("d", zeri) for cc in comune_di for c in cc} if metro_comuni else {}
    )
    diagnosi = {
        c: DiagnosiComune(array("d", zeri), array("d", zeri), array("d", zeri)) for c in orario
    }
    # Le serie del benchmark contano solo le celle misurate: una cella senza
    # pioggia ha il punteggio del solo terreno, che vi si leggerebbe come un
    # giorno calmo (#894). NaN = nessuna cella del comune misurata a quell'ora.
    # `orario` resta com'era: ne leggono i conti per comune del backtest.
    etichetta = os.getenv("LIMEN_BACKTEST_SERIE", "").strip()
    ignoti = array("d", [math.nan]) * len(hours)
    misurato: dict[str, array[float]] = {c: array("d", ignoti) for c in orario} if etichetta else {}
    for i, cc in enumerate(comune_di):
        if cells[i][0].pioggia_riferimento_mm is not None:
            for c in cc:
                diagnosi[c].senza_riferimento = False
    cumulata = thresholds.cumulata
    ore_pioggia = max((48, *(cumulata.durate_lunghe if cumulata else ())))
    for h, t in enumerate(hours):
        if h % 24 == 0:
            # Il laboratorio legge questa riga per dire a che punto è (#834).
            log.info("backtest.avanzamento", aoi_id=aoi_id, ore_fatte=h, ore_totali=len(hours))
        # Slice each node's antecedent series once, then reuse across the
        # (many) cells that map to that node.
        node_slice = [
            _synthesise_rainfall(samples=node_rainfall[n], as_of=t, window_hours=ore_pioggia)
            for n in range(len(nodes))
        ]
        stato = [
            (a.api(t), a.suolo(t)) if a is not None else (None, None) for a in antecedenti or []
        ]
        bundles: list[CellFeatureBundle] = []
        for i, (sf, _lon, _lat) in enumerate(cells):
            api_mm, suolo = (
                stato[cell_node[i] if len(stato) == len(nodes) else 0] if stato else (None, None)
            )
            mese = api_riferimento[i][t.month - 1] if api_riferimento else None
            bundle = CellFeatureBundle(
                aoi_id=aoi_id,
                cell_id=sf.cell_id,
                static=sf,
                dynamic=DynamicInputs(
                    valuation_time=t,
                    rainfall=node_slice[cell_node[i]],
                    api_30_mm=api_mm,
                    api_baseline_mm=mese[0] if mese else None,
                    api_sigma_mm=mese[1] if mese else None,
                    soil_moisture_0_7=suolo,
                    seismic_history=(scosse or {}).get(sf.cell_id, ()),
                ),
            )
            bundles.append(bundle)
        punteggi = engine.score_many(bundles)
        if carico is not None:
            per_ora.append(array("f", (r.score for r in punteggi)))
        for i, ((sf, _lon, _lat), scored) in enumerate(zip(cells, punteggi, strict=True)):
            punteggi_max[i] = max(punteggi_max[i], scored.score)
            for comune in comune_di[i] if orario else ():
                serie = orario[comune]
                d = diagnosi[comune]
                bd = scored.breakdown
                if isinstance(bd, ComponentBreakdown):
                    d.innesco[h] = max(d.innesco[h], _innesco(bd, cumulata))
                    if scored.score >= serie[h]:
                        d.s[h], d.m[h] = bd.s, bd.m
                serie[h] = max(serie[h], scored.score)
                # Dall'ingresso, uguale per ogni motore: lo sfidante ML non
                # scrive i segnali, e il suo measured() direbbe sempre sì.
                if misurato and bundles[i].dynamic.rainfall.measured:
                    m = misurato[comune]
                    if not m[h] >= scored.score:
                        m[h] = scored.score
            if sf.cell_id in punteggi_verita:
                punteggi_verita[sf.cell_id].append((t, scored.score))
            if carico is None and _level_at_least(scored.level, alert_level):
                alerts_total += 1
                alerted_cells.add(sf.cell_id)
                if sf.cell_id in alert_times:
                    alert_times[sf.cell_id].append(t)

    if misurato:
        scrivi_serie(aoi_id, start, end, etichetta if motore == "V1" else motore, misurato, hours)

    soglia_carico: float | None = None
    if carico is not None:
        soglia_carico = _soglia_quota(per_ora, carico)
        for h, riga in enumerate(per_ora):
            for i, v in enumerate(riga):
                if v >= soglia_carico:
                    alerts_total += 1
                    cell_id = cells[i][0].cell_id
                    alerted_cells.add(cell_id)
                    if cell_id in alert_times:
                        alert_times[cell_id].append(hours[h])
        configurazione += f"; {motore} in allerta a punteggio ≥ {soglia_carico:.4f}"
    else:
        # Le celle-ora in allerta partono da `alert_level` (High di default),
        # la sezione per comune da Moderato: senza dirlo, «0 celle-ora» accanto
        # al 95 % di comuni-giorno sembrava un errore (audit #345, A4).
        configurazione += f"; celle in allerta da {alert_level.value} in su"

    hits, misses, leads = _match_truth(
        alert_times, truth, lead_max_hours=lead_max_hours, tolleranza=tolleranza
    )

    false_alarms = max(0, len(alerted_cells) - hits)
    hit_rate = hits / len(truth) if truth else 0.0
    far = false_alarms / (hits + false_alarms) if (hits + false_alarms) else 0.0
    mean_lead = sum(leads) / len(leads) if leads else 0.0
    a_carico = (
        colte_a_carico(
            punteggi_max,
            punteggi_verita,
            truth,
            carico=gate.carico_riferimento,
            lead_max_hours=lead_max_hours,
            tolleranza=tolleranza,
        )
        if gate.carico_riferimento is not None
        else None
    )
    comuni = None
    if metro_comuni is not None and cella_comune is not None:
        verita_comuni: dict[str, datetime] = {}
        tolleranza_comuni: dict[str, float] = {}
        for cella, evento in truth.items():
            for c in cella_comune.get(cella, ()):
                if c not in verita_comuni or evento < verita_comuni[c]:
                    verita_comuni[c] = evento
                    tolleranza_comuni[c] = (tolleranza or {}).get(cella, 0.0)
        comuni = per_comune(
            orario,
            hours,
            verita_comuni,
            soglia_classe=thresholds.classes.moderate.lo,
            finestra_ore=metro_comuni.finestra_ore,
            carico=metro_comuni.carico_massimo,
            tolleranza=tolleranza_comuni,
            # Lo sfidante ML non ha i termini del V1: niente diagnosi.
            diagnosi=diagnosi if isinstance(engine, MultiFactorScoringEngine) else None,
            cancello_soglia=(
                thresholds.cancello_innesco.soglia if thresholds.cancello_innesco else None
            ),
        )

    report = _write_report(
        aoi_id=aoi_id,
        start=start,
        end=end,
        cells_scored=len(cells),
        truth_events=len(truth),
        alerts_total=alerts_total,
        hits=hits,
        false_alarms=false_alarms,
        misses=misses,
        hit_rate=hit_rate,
        far=far,
        mean_lead=mean_lead,
        thresholds_hit_min=gate.hit_rate_min,
        thresholds_far_max=gate.far_max,
        thresholds_lead_min=gate.lead_time_hours_min,
        thresholds_discriminazione_min=gate.discriminazione_min,
        quota_allertate=len(alerted_cells) / len(cells) if cells else 0.0,
        configurazione=configurazione,
        a_carico=a_carico,
        comuni=comuni,
        metro_comuni=metro_comuni,
        motore=motore,
    )

    return _BacktestMetrics(
        aoi_id=aoi_id,
        truth_events=len(truth),
        alerts_total=alerts_total,
        hits=hits,
        false_alarms=false_alarms,
        misses=misses,
        hit_rate=hit_rate,
        far=far,
        mean_lead_hours=mean_lead,
        report_path=report,
        celle=len(cells),
        celle_ore=len(cells) * len(hours),
    )


def _soglia_quota(per_ora: list[array[float]], quota: float) -> float:
    """Il punteggio che mette in allerta **al massimo** la quota ``quota`` delle celle-ora.

    Un calibratore isotonico dà gradini: molti valori uguali. Se il pari merito
    sul k-esimo sforerebbe la quota, la soglia sale al valore distinto
    successivo, così lo sfidante non vince accendendo più della V1 (#483). Una
    quota zero non accende niente, e nemmeno lo zero.

    È ``limen_core.verification.cutoff_at_most``, con le stesse risposte.
    """
    return cutoff_at_most(per_ora, quota)


def scrivi_serie(
    aoi_id: str,
    start: datetime,
    end: datetime,
    etichetta: str,
    orario: Mapping[str, Sequence[float]],
    hours: list[datetime],
) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    nome = etichetta.replace("/", "-").replace(" ", "_")
    out = REPORTS_DIR / f"serie_landslide_{aoi_id}_{start.date()}_{end.date()}_{nome}.csv.gz"
    out.write_bytes(serie_csv_gz("landslide", etichetta, serie_da_orario(orario, hours)))
    log.info("backtest.serie", percorso=str(out), comuni=len(orario))
    return out


def suffisso_report(motore: str) -> str:
    """Il suffisso del report di un motore.

    Lo sfidante ML tiene ``_sfidante``: è il nome archiviato per il gate #483.
    Gli altri motori hanno il loro, o si sovrascriverebbero a vicenda.
    """
    if motore == "V1":
        return ""
    if motore.startswith("sfidante"):
        return "_sfidante"
    return f"_{motore}"


def _write_report(
    *,
    aoi_id: str,
    start: datetime,
    end: datetime,
    cells_scored: int,
    truth_events: int,
    alerts_total: int,
    hits: int,
    false_alarms: int,
    misses: int,
    hit_rate: float,
    far: float,
    mean_lead: float,
    thresholds_hit_min: float | None,
    thresholds_far_max: float | None,
    thresholds_lead_min: float,
    thresholds_discriminazione_min: float | None = None,
    quota_allertate: float = 0.0,
    configurazione: str = "tutto il catalogo",
    a_carico: tuple[float, float, int] | None = None,
    comuni: PerComune | None = None,
    metro_comuni: MetricaComuni | None = None,
    motore: str = "V1",
) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    suffisso = suffisso_report(motore)
    out = REPORTS_DIR / f"backtest_{aoi_id}_{start.date()}_{end.date()}{suffisso}.md"
    if thresholds_hit_min is None:
        riga_hit = f"- **Hit rate**: {hit_rate:.2%} (non è un gate, vedi #243)"
    else:
        esito_hit = "PASS" if hit_rate >= thresholds_hit_min else "FAIL"
        riga_hit = (
            f"- **Hit rate**: {hit_rate:.2%} (target ≥ {thresholds_hit_min:.0%}) — **{esito_hit}**"
        )
    righe_carico = []
    if a_carico is not None:
        soglia, effettivo, colte = a_carico
        quota = colte / truth_events if truth_events else 0.0
        righe_carico = [
            f"- **Colte a parità di carico**: {quota:.2%} ({colte}) con il {effettivo:.2%} "
            f"di celle in allerta (punteggio ≥ {soglia:.4f}) — il confronto fra varianti",
        ]
    righe_comuni = (
        _righe_comuni(comuni, metro_comuni)
        if comuni is not None and metro_comuni is not None
        else []
    )
    discriminazione = hit_rate / quota_allertate if quota_allertate else 0.0
    pass_lead = "PASS" if mean_lead >= thresholds_lead_min else "FAIL"

    lines = [
        f"# Limen backtest report — AOI `{aoi_id}` — {motore}",
        "",
        f"Window: **{start.isoformat()} → {end.isoformat()}**",
        f"Generated: {datetime.now(UTC).isoformat()}",
        "",
        f"- Cells scored per hour: **{cells_scored}**",
        f"- Configurazione: {configurazione}",
        f"- Truth events (in window): **{truth_events}**",
        f"- Alert-level cell-hours: **{alerts_total}**",
        f"- Hits: **{hits}**, false alarms: **{false_alarms}**, misses: **{misses}**",
        "",
        "## §2.5 metrics",
        "",
        riga_hit,
        *righe_carico,
        *_righe_gate_far_e_discriminazione(
            far=far,
            far_max=thresholds_far_max,
            quota_allertate=quota_allertate,
            discriminazione=discriminazione,
            discriminazione_min=thresholds_discriminazione_min,
        ),
        f"- **Mean lead time**: {mean_lead:.1f} h "
        f"(target ≥ {thresholds_lead_min:.0f} h) — **{pass_lead}**",
        "",
        *righe_comuni,
    ]
    provenienza.scrivi_report(out, "\n".join(lines))
    metriche = metriche_report(
        aoi_id=aoi_id,
        start=start,
        end=end,
        motore=motore,
        configurazione=configurazione,
        cells_scored=cells_scored,
        truth_events=truth_events,
        alerts_total=alerts_total,
        hits=hits,
        false_alarms=false_alarms,
        misses=misses,
        hit_rate=hit_rate,
        far=far,
        mean_lead=mean_lead,
        quota_allertate=quota_allertate,
        a_carico=a_carico,
        comuni=comuni,
        metro_comuni=metro_comuni,
    )
    gemello_metriche(out).write_text(
        json.dumps(metriche, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return out


def gemello_metriche(report: Path) -> Path:
    """Il ``.metriche.json`` accanto al report: lo legge il laboratorio (#834)."""
    return report.with_suffix(".metriche.json")


def metriche_report(
    *,
    aoi_id: str,
    start: datetime,
    end: datetime,
    motore: str,
    configurazione: str,
    cells_scored: int,
    truth_events: int,
    alerts_total: int,
    hits: int,
    false_alarms: int,
    misses: int,
    hit_rate: float,
    far: float,
    mean_lead: float,
    quota_allertate: float,
    a_carico: tuple[float, float, int] | None,
    comuni: PerComune | None,
    metro_comuni: MetricaComuni | None,
) -> dict[str, Any]:
    """Pure: i numeri del report, strutturati, senza ricalcolarne nessuno.

    Il laboratorio li mostra accanto al report: devono essere gli stessi, non
    una seconda misura (#834, «metriche UI corrispondono ai report»). Una
    soglia infinita (nessun punteggio positivo da accendere) diventa ``None``:
    ``Infinity`` non è JSON, e Postgres rifiuterebbe la riga.
    """

    def finita(x: float) -> float | None:
        return x if math.isfinite(x) else None

    per_comune: dict[str, Any] | None = None
    if comuni is not None and metro_comuni is not None:
        per_comune = {
            "eventi": comuni.eventi,
            "finestra_ore": metro_comuni.finestra_ore,
            "colti_classe": comuni.colti_classe,
            "carico_classe": comuni.carico_classe,
            "carico_massimo": metro_comuni.carico_massimo,
            "obiettivo": metro_comuni.obiettivo,
            "soglia_carico": finita(comuni.soglia_carico),
            "colti_carico": comuni.colti_carico,
            "carico_effettivo": comuni.carico_effettivo,
            "mancati": len(comuni.mancati),
        }
    a_parita: dict[str, Any] | None = None
    if a_carico is not None:
        soglia, effettivo, colte = a_carico
        a_parita = {"soglia": finita(soglia), "carico_effettivo": effettivo, "colte": colte}
    return {
        "aoi": aoi_id,
        "inizio": start.isoformat(),
        "fine": end.isoformat(),
        "motore": motore,
        "configurazione": configurazione,
        "celle": cells_scored,
        "per_cella": {
            "eventi": truth_events,
            "celle_ore_in_allerta": alerts_total,
            "colti": hits,
            "falsi_allarmi": false_alarms,
            "mancati": misses,
            "hit_rate": hit_rate,
            "far": far,
            "anticipo_medio_ore": mean_lead,
            "quota_celle_in_allerta": quota_allertate,
            "a_parita_di_carico": a_parita,
        },
        "per_comune": per_comune,
    }


_NESSUNA_SOGLIA = " (nessuna soglia sotto il carico: troppi pari merito)"


def _righe_comuni(c: PerComune, metro: MetricaComuni) -> list[str]:
    def quota(n: int) -> float:
        return n / c.eventi if c.eventi else 0.0

    esito = (
        "PASS"
        if c.eventi
        and quota(c.colti_carico) >= metro.obiettivo
        and c.carico_effettivo <= metro.carico_massimo + 1e-9
        else "FAIL"
    )
    finestra = f"{metro.finestra_ore:.0f} h"
    return [
        "## Per comune (il metro dell'epica #345)",
        "",
        f"- Comuni con un evento: **{c.eventi}**",
        f"- **Colti ≥ Moderato entro {finestra}**: {quota(c.colti_classe):.2%} "
        f"({c.colti_classe}) con il {c.carico_classe:.2%} di comuni-giorno ≥ Moderato",
        f"- **Colti con il {metro.carico_massimo:.0%} di comuni-giorno in allerta**: "
        f"{quota(c.colti_carico):.2%} ({c.colti_carico}), punteggio ≥ {c.soglia_carico:.4f}"
        f"{_NESSUNA_SOGLIA if math.isinf(c.soglia_carico) else ''}, "
        f"carico effettivo {c.carico_effettivo:.2%} "
        f"(target ≥ {metro.obiettivo:.0%}) — **{esito}**",
        "",
        *_righe_mancati(c.mancati, finestra),
    ]


def _righe_mancati(mancati: tuple[Mancato, ...], finestra: str) -> list[str]:
    """I comuni sotto Moderato in tutta la finestra, con la causa (#712)."""
    if not mancati:
        return []
    cause: dict[str, int] = {}
    for x in mancati:
        cause[x.causa] = cause.get(x.causa, 0) + 1
    return [
        f"### Comuni mancati ≥ Moderato entro {finestra}: {len(mancati)}",
        "",
        "Innesco: il massimo nella finestra del termine che entra in M (cumulata",
        "relativa al riferimento o Caine), fra le celle del comune. Punteggio, S e M",
        "nell'ora del punteggio più alto.",
        "",
        *(f"- {causa}: **{n}**" for causa, n in sorted(cause.items(), key=lambda kv: -kv[1])),
        "",
        "| Comune | Evento (UTC) | Punteggio | S | M | Innesco | Causa |",
        "|---|---|---|---|---|---|---|",
        *(
            f"| {x.comune} | {x.evento:%Y-%m-%d %H:%M} | {x.punteggio:.3f} | {x.s:.3f} "
            f"| {x.m:.3f} | {x.innesco:.2f} | {x.causa} |"
            for x in mancati
        ),
        "",
    ]


async def _fetch_cella_comune(aoi_id: str) -> dict[str, tuple[str, ...]]:
    """Il comune di ogni cella, più i comuni senza celle proprie che la
    intersecano (migrazione 067): Atrani conta, come nel rollup operativo."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT cc.cell_id, cc.istat_code
            FROM cell_comune_tutte cc
            JOIN grid_cells g ON g.id = cc.cell_id
            WHERE g.aoi_id = $1
            """,
            aoi_id,
        )
    comuni: dict[str, tuple[str, ...]] = {}
    for r in rows:
        comuni[str(r["cell_id"])] = (*comuni.get(str(r["cell_id"]), ()), str(r["istat_code"]))
    return comuni


# ---------------------------------------------------------------------------
# Open-Meteo historical fetch (one ERA5 series per sampling node)
# ---------------------------------------------------------------------------
async def _antecedenti_regione(
    aoi_id: str,
    bbox: tuple[float, ...],
    start: datetime,
    end: datetime,
    *,
    model: str | None = None,
) -> Antecedenti | None:
    """Gli antecedenti al centro dell'area, come li legge lo sweep operativo.

    ``model`` è quello della pioggia: l'istanza Open-Meteo propria, senza un
    modello nominato, risponde con tutti null e l'umidità resterebbe neutra.
    """
    snapshot = await OpenMeteoHttpClient().get_meteo_snapshot(
        aoi_id=aoi_id,
        bbox=(bbox[0], bbox[1], bbox[2], bbox[3]),
        window_start=start - timedelta(days=31),
        window_end=end,
        use_archive=True,
        model=model,
    )
    return Antecedenti.da_serie(list(snapshot.samples)) if snapshot is not None else None


def suolo_misurato(antecedenti: Sequence[Antecedenti | None]) -> bool:
    """Falso se nessun nodo ha un'ora di umidità: il motore userebbe il neutro."""
    return any(a is not None and a.umidita for a in antecedenti)


def rain_was_measured(node_rainfall: Sequence[SerieNodo]) -> bool:
    """False when no node received a single drop over the whole window.

    The archive answers an unavailable model with nulls, and the parser reads
    a null as 0 mm: indistinguishable, per sample, from a dry hour. Over a
    whole region and a whole window, though, all-zero is not a climate.
    """
    return any(v > 0 for serie in node_rainfall for v in serie.mm)


def _fetta(
    ore: Mapping[datetime, list[float | None]], primo: int, quanti: int
) -> dict[datetime, list[float | None]]:
    """La pioggia per ora dei soli nodi ``primo .. primo + quanti``."""
    return {t: v[primo : primo + quanti] for t, v in ore.items()}


async def _pioggia_compatta(
    nodes: list[tuple[float, float]],
    *,
    inizio: datetime,
    fine: datetime,
    model: str | None,
    with_soil: bool = False,
    trasforma: Callable[[int, list[list[WeatherSample]]], list[list[WeatherSample]]] | None = None,
) -> list[SerieNodo]:
    """La pioggia oraria di ogni nodo, letta a lotti di `_LOTTO_NODI` nodi.

    ``trasforma`` riceve l'indice del primo nodo del lotto e la sua serie
    grezza, prima che sia compattata (la pioggia del radar, quella emessa).
    """
    client = OpenMeteoHttpClient()
    out: list[SerieNodo] = []
    for primo in range(0, len(nodes), _LOTTO_NODI):
        lotto = nodes[primo : primo + _LOTTO_NODI]
        grezzo = await client.get_rainfall_grid(
            nodes=lotto,
            window_start=inizio,
            window_end=fine,
            batch_size=_LOTTO_NODI,
            model=model,
            with_soil=with_soil,
        )
        if len(grezzo) != len(lotto):
            # Un lotto disallineato non deve spostare la pioggia sui nodi sbagliati.
            log.warning(
                "backtest.rainfall.node_count",
                expected=len(lotto),
                got=len(grezzo),
                primo_nodo=primo,
            )
            grezzo = (grezzo + [[] for _ in lotto])[: len(lotto)]
        if trasforma is not None:
            grezzo = trasforma(primo, grezzo)
        out.extend(compatta(grezzo, out[-1].ore if out else None))
    return out


async def _fetch_rainfall_grid(
    *,
    nodes: list[tuple[float, float]],
    start: datetime,
    end: datetime,
    model: str | None = None,
) -> list[SerieNodo]:
    """One antecedent-inclusive precipitation series per sampling node."""
    return await _pioggia_compatta(nodes, inizio=start - timedelta(hours=48), fine=end, model=model)


# ---------------------------------------------------------------------------
# CLI runner
# ---------------------------------------------------------------------------
def _distanza_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(a))


async def scosse_storiche(
    cells: list[tuple[StaticFactors, float, float]],
    *,
    bbox: tuple[float, float, float, float],
    start: datetime,
    end: datetime,
    seismic: SeismicBlock,
    cache: Path | None = None,
) -> dict[str, tuple[SeismicHistoryEvent, ...]]:
    """Per cella, i terremoti della finestra che l'hanno scossa oltre
    ``seismic.pga_min_g`` secondo la ShakeMap INGV (#287).

    Un evento senza ShakeMap (404), o con una griglia illeggibile, non scuote
    nessuna cella: come in produzione, nessuna attenuazione inventata. Un
    INGV che non risponde invece solleva :class:`IngvNonDisponibileError`:
    un report «con E» senza i terremoti sarebbe il riferimento con
    un'etichetta sbagliata (Codex, #310).
    Il riquadro si allarga di un grado: un M 5 appena fuori dall'AOI la
    scuote eccome.
    """
    from limen.integrations.ingv.shakemap_client import IngvHttpClient
    from limen.integrations.ingv.shakemap_grid import (
        GrigliaNonValidaError,
        celle_scosse,
        leggi_griglia,
    )

    client = IngvHttpClient()
    w, s, e, n = bbox
    eventi = await client.fetch_events(
        bbox=(w - 1.0, s - 1.0, e + 1.0, n + 1.0),
        # Anche i terremoti che abbassano ancora la soglia di pioggia (#441).
        start=start - timedelta(days=seismic.giorni_da_leggere),
        end=end,
        min_magnitude=seismic.min_magnitude,
        solleva=True,
    )
    per_cella: dict[str, list[SeismicHistoryEvent]] = {}
    for ev in eventi:
        file = None if cache is None else cache / f"{ev.id}.xml"
        if file is not None and file.exists():
            grezzo: bytes | None = file.read_bytes()
        else:
            grezzo = await client.fetch_shakemap_grid(ev.id, solleva=True)
            if grezzo is not None and file is not None:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(grezzo)
        if grezzo is None:
            log.info("backtest.sismica.senza_shakemap", event_id=ev.id, magnitudo=ev.magnitude)
            continue
        try:
            griglia = await asyncio.to_thread(leggi_griglia, grezzo)
        except GrigliaNonValidaError as exc:
            log.warning("backtest.sismica.griglia", event_id=ev.id, error=str(exc))
            continue
        # Lo stesso conto del job di produzione.
        posizioni = [(i, lon, lat) for i, (_, lon, lat) in enumerate(cells)]
        scosse = celle_scosse(griglia, posizioni, seismic.pga_min_g)
        for i, pga in scosse:
            sf, lon, lat = cells[i]
            per_cella.setdefault(sf.cell_id, []).append(
                SeismicHistoryEvent(
                    event_id=ev.id,
                    origin_time=ev.time,
                    magnitude=ev.magnitude,
                    distance_km=_distanza_km(lon, lat, ev.longitude, ev.latitude),
                    pga_g=pga,
                )
            )
        log.info(
            "backtest.sismica.evento", event_id=ev.id, magnitudo=ev.magnitude, celle=len(scosse)
        )
    return {cella: tuple(lista) for cella, lista in per_cella.items()}


def _parse_dt(env_name: str, default: datetime) -> datetime:
    raw = os.getenv(env_name)
    if not raw:
        return default
    parsed = datetime.fromisoformat(raw)
    # Una data scritta a mano (`2019-11-01`) non porta il fuso, e piu' avanti
    # finisce a confronto con i campioni di pioggia, che ce l'hanno: senza
    # questa riga il comando muore a meta' con "can't compare offset-naive and
    # offset-aware datetimes". Il default e' gia' in UTC, quindi il difetto si
    # vedeva solo passando la finestra da variabile d'ambiente.
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def precisioni_fino_a(massima: str, scala: tuple[str, ...] = PRECISIONI_LUOGO) -> list[str]:
    """Le precisioni ammesse con ``massima`` come la più larga: ``P10`` tiene
    ``P0``, ``P1`` e ``P10``."""
    return list(scala[: scala.index(massima) + 1])


def _righe_gate_far_e_discriminazione(
    *,
    far: float,
    far_max: float | None,
    quota_allertate: float,
    discriminazione: float,
    discriminazione_min: float | None,
) -> list[str]:
    """Le righe del FAR e della discriminazione, gate o solo informazione."""
    if far_max is None:
        riga_far = f"- **FAR**: {far:.2%} (non è un gate a 1 km², vedi #122)"
    else:
        esito = "PASS" if far <= far_max else "FAIL"
        riga_far = f"- **FAR**: {far:.2%} (target ≤ {far_max:.0%}) — **{esito}**"
    riga_disc = (
        f"- **Discriminazione**: {discriminazione:.2f} "
        f"(hit rate su {quota_allertate:.2%} di celle in allerta)"
    )
    if discriminazione_min is not None:
        esito = "PASS" if discriminazione >= discriminazione_min else "FAIL"
        riga_disc += f" (target ≥ {discriminazione_min:.1f}) — **{esito}**"
    return [riga_far, riga_disc]


def descrivi_verita(
    precisioni: list[str] | None,
    sorgenti: list[str] | None,
    precisioni_data: list[str] | None = None,
    tolleranza_ore: float = 0.0,
) -> str:
    parti = [
        f"precisione {precisioni[-1]} o migliore" if precisioni else "ogni precisione",
        f"sorgenti {', '.join(sorgenti)}" if sorgenti else "ogni sorgente",
    ]
    if precisioni_data:
        parti.append(f"data {precisioni_data[-1]} o migliore")
    if tolleranza_ore:
        parti.append(f"date senza ora ±{tolleranza_ore:g} h")
    return "; ".join(parti)


def descrivi_correzioni(overlay: LandslideOverlay) -> str:
    """Le correzioni del catalogo applicate alla verità, per la provenienza."""
    eventi = len(overlay.overlays)
    impronta = (overlay.digest or "")[:12]
    return f"{eventi} righe di frana corrette da event_corrections (impronta {impronta})"


def soglia_pioggia_da_env(raw: str) -> SogliaPioggiaSismica | Literal["yaml"] | None:
    """``LIMEN_BACKTEST_SOGLIA_SISMICA``: vuota = YAML, ``no`` = senza,
    ``riduzione_max,memoria_giorni`` = quella, letta per ``3·memoria`` giorni.

    Solleva :class:`ValueError` su un valore che non è niente di questi.
    """
    raw = raw.strip()
    if not raw:
        return "yaml"
    if raw == "no":
        return None
    parti = raw.split(",")
    if len(parti) != 2:
        raise ValueError(f"attesi riduzione_max,memoria_giorni: {raw!r}")
    riduzione, memoria = (float(x) for x in parti)
    try:
        return SogliaPioggiaSismica(
            riduzione_max=riduzione,
            memoria_giorni=memoria,
            lookback_giorni=math.ceil(3 * memoria),
        )
    except ValidationError as exc:
        raise ValueError(str(exc)) from exc


def soglie_backtest(
    pga_min_g: float | None = None,
    soglia_pioggia: SogliaPioggiaSismica | Literal["yaml"] | None = "yaml",
) -> RegionalThresholds:
    """Le soglie frana del pacchetto, con ``seismic.pga_min_g`` e
    ``seismic.soglia_pioggia`` sovrascritte se date."""
    soglie = load_regional_thresholds()
    update: dict[str, object] = {}
    if pga_min_g is not None:
        update["pga_min_g"] = pga_min_g
    if soglia_pioggia != "yaml":
        update["soglia_pioggia"] = soglia_pioggia
    if not update:
        return soglie
    seismic = soglie.seismic.model_copy(update=update)
    return soglie.model_copy(update={"seismic": seismic})


def con_scelta_evento(soglie: RegionalThresholds, scelta: str) -> RegionalThresholds:
    """Le soglie con ``caine.event_reconstruction.scelta_evento`` sovrascritta."""
    ricostruzione = soglie.caine.event_reconstruction.model_copy(update={"scelta_evento": scelta})
    caine = soglie.caine.model_copy(update={"event_reconstruction": ricostruzione})
    return soglie.model_copy(update={"caine": caine})


def cancello_da_env(raw: str) -> CancelloInnescoBlock | None:
    """``tetto`` o ``soglia:tetto``; vuoto ⇒ nessun cancello. ``ValueError`` se malformato."""
    raw = raw.strip()
    if not raw:
        return None
    parti = raw.split(":")
    if len(parti) > 2:
        raise ValueError(f"atteso tetto o soglia:tetto, non {raw!r}")
    try:
        if len(parti) == 1:
            return CancelloInnescoBlock(tetto=float(parti[0]))
        return CancelloInnescoBlock(soglia=float(parti[0]), tetto=float(parti[1]))
    except (ValidationError, ValueError) as exc:
        raise ValueError(str(exc)) from exc


def _parse_level(env_name: str, default: RiskLevel) -> RiskLevel:
    raw = os.getenv(env_name)
    if not raw:
        return default
    try:
        return RiskLevel(raw)
    except ValueError:
        log.warning("backtest.bad_level", value=raw)
        return default


async def run() -> int:
    """Run backtest for the configured AOI(s) and window."""
    start = _parse_dt("LIMEN_BACKTEST_START", _DEFAULT_START)
    end = _parse_dt("LIMEN_BACKTEST_END", _DEFAULT_END)
    alert_level = _parse_level("LIMEN_BACKTEST_HIGH_LEVEL", RiskLevel.High)
    single_aoi = os.getenv("LIMEN_BACKTEST_AOI")
    rain_model = os.getenv("LIMEN_BACKTEST_RAIN_MODEL", _DEFAULT_RAIN_MODEL).strip() or None
    node_deg = float(os.getenv("LIMEN_BACKTEST_RAIN_NODE_DEG", str(_RAIN_NODE_DEG)))
    lead_max = float(os.getenv("LIMEN_BACKTEST_LEAD_MAX_HOURS", str(_DEFAULT_LEAD_MAX_HOURS)))
    # Come la produzione (`regione`), per nodo (la variante da misurare), o al
    # valore neutro di prima (`neutro`).
    modo = os.getenv("LIMEN_BACKTEST_ANTECEDENT", "regione").strip() or "regione"
    if modo not in ("regione", "nodo", "neutro"):
        log.error("backtest.bad_antecedent", value=modo)
        return 1
    precisione = os.getenv("LIMEN_BACKTEST_PRECISIONE", "").strip().upper()
    if precisione and precisione not in PRECISIONI_LUOGO:
        log.error("backtest.bad_precisione", value=precisione, ammesse=PRECISIONI_LUOGO)
        return 1
    precisioni = precisioni_fino_a(precisione) if precisione else None
    precisione_data = os.getenv("LIMEN_BACKTEST_PRECISIONE_DATA", "").strip().upper()
    if precisione_data and precisione_data not in PRECISIONI_DATA:
        log.error("backtest.bad_precisione_data", value=precisione_data, ammesse=PRECISIONI_DATA)
        return 1
    precisioni_data = (
        precisioni_fino_a(precisione_data, PRECISIONI_DATA) if precisione_data else None
    )
    try:
        tolleranza_ore = float(os.getenv("LIMEN_BACKTEST_TOLLERANZA_DATA_ORE", "").strip() or 0)
    except ValueError:
        tolleranza_ore = -1.0
    if tolleranza_ore < 0:
        log.error(
            "backtest.bad_tolleranza_data", value=os.getenv("LIMEN_BACKTEST_TOLLERANZA_DATA_ORE")
        )
        return 1
    scelta_evento = os.getenv("LIMEN_BACKTEST_SCELTA_EVENTO", "").strip()
    if scelta_evento and scelta_evento not in SCELTE_EVENTO:
        log.error("backtest.bad_scelta_evento", value=scelta_evento, ammesse=SCELTE_EVENTO)
        return 1
    sorgenti = [
        x.strip() for x in os.getenv("LIMEN_BACKTEST_SORGENTI", "").split(",") if x.strip()
    ] or None
    litologia = os.getenv("LIMEN_BACKTEST_LITOLOGIA", "db").strip() or "db"
    if litologia not in ("db", "carta"):
        log.error("backtest.bad_litologia", value=litologia)
        return 1
    sismica = os.getenv("LIMEN_BACKTEST_SISMICA", "no").strip() or "no"
    if sismica not in ("no", "shakemap"):
        log.error("backtest.bad_sismica", value=sismica)
        return 1
    pga_env = os.getenv("LIMEN_BACKTEST_PGA_MIN_G", "").strip()
    try:
        pga_min_g = float(pga_env) if pga_env else None
    except ValueError:
        log.error("backtest.bad_pga_min_g", value=pga_env)
        return 1
    if pga_min_g is not None and pga_min_g <= 0:
        log.error("backtest.bad_pga_min_g", value=pga_env)
        return 1
    try:
        soglia_pioggia = soglia_pioggia_da_env(os.getenv("LIMEN_BACKTEST_SOGLIA_SISMICA", ""))
    except ValueError as exc:
        log.error("backtest.bad_soglia_sismica", error=str(exc))
        return 1
    soglie = soglie_backtest(pga_min_g, soglia_pioggia)
    regionali = os.getenv("LIMEN_BACKTEST_SOGLIE_REGIONALI", "").strip()
    if regionali not in ("", "0", "1"):
        log.error("backtest.bad_soglie_regionali", value=regionali)
        return 1
    if regionali == "1":
        from limen.core.scoring.soglie_regionali import con_soglie_regionali

        soglie = con_soglie_regionali(soglie)
    try:
        cancello = cancello_da_env(os.getenv("LIMEN_BACKTEST_CANCELLO_INNESCO", ""))
    except ValueError as exc:
        log.error("backtest.bad_cancello_innesco", error=str(exc))
        return 1
    if cancello is not None:
        soglie = soglie.model_copy(update={"cancello_innesco": cancello})
    if scelta_evento:
        soglie = con_scelta_evento(soglie, scelta_evento)
    cache_env = os.getenv("LIMEN_BACKTEST_SHAKEMAP_CACHE", "").strip()
    cache_shakemap = Path(cache_env) if cache_env else None
    pioggia = os.getenv("LIMEN_BACKTEST_PIOGGIA", "modello").strip() or "modello"
    if pioggia not in ("modello", "radar", "merging", "pluviometri", "emessa") or (
        pioggia != "modello" and modo == "neutro"
    ):
        log.error("backtest.bad_pioggia", value=pioggia, antecedent=modo)
        return 1
    anticipo = 0
    modello_emesso = ""
    if pioggia == "emessa":
        from limen.cli.pioggia_emessa import (
            VARIABILE_PER_ANTICIPO,
            PioggiaEmessaError,
            controlla_finestra,
        )

        anticipo_env = os.getenv("LIMEN_BACKTEST_ANTICIPO", "24").strip() or "24"
        if not anticipo_env.isdigit() or int(anticipo_env) not in VARIABILE_PER_ANTICIPO:
            log.error(
                "backtest.bad_anticipo", value=anticipo_env, ammessi=list(VARIABILE_PER_ANTICIPO)
            )
            return 1
        anticipo = int(anticipo_env)
        modello_emesso = (
            os.getenv("LIMEN_BACKTEST_MODELLO_EMESSO", "ecmwf_ifs025").strip() or "ecmwf_ifs025"
        )
        try:
            controlla_finestra(start)
        except PioggiaEmessaError as exc:
            log.error("backtest.pioggia_emessa_finestra", error=str(exc))
            return 1
    archivio: SriArchive | MergingArchive | None = None
    if pioggia == "radar":
        from limen.integrations.dpc.sri_archive import SriArchive

        zarr = os.getenv("LIMEN_BACKTEST_RADAR_ZARR")
        archivio = SriArchive(Path(zarr) if zarr else radice_dati() / _RADAR_ZARR)
    elif pioggia == "merging":
        from limen.config.settings import get_settings
        from limen.integrations.dpc.merging_archive import MergingArchive

        cfg = get_settings().radar_archive
        if not cfg.attivo:
            log.error("backtest.merging_non_configurato", hint="RADAR_ARCHIVE__CARTELLA")
            return 1
        archivio = MergingArchive(Path(cfg.cartella))
    try:
        durate = durate_da_env(os.getenv("LIMEN_BACKTEST_DURATE", ""))
    except ValueError as exc:
        log.error("backtest.bad_durate", error=str(exc))
        return 1
    if durate and soglie.cumulata is None:
        log.error("backtest.durate_senza_cumulata")
        return 1
    if durate and soglie.cumulata is not None:
        soglie = soglie.model_copy(
            update={
                "cumulata": soglie.cumulata.model_validate(
                    {**soglie.cumulata.model_dump(), "durate_lunghe": list(durate)}
                )
            }
        )
    cumulata = soglie.cumulata
    # Il riferimento della pioggia antecedente (#357): `nazionale` come lo
    # sweep di oggi, o la media e deviazione del nodo nel mese, dal file di
    # `limen rain-accumulation-climatology`.
    api_rif = os.getenv("LIMEN_BACKTEST_API_RIFERIMENTO", "nazionale").strip() or "nazionale"
    clima_env = os.getenv("LIMEN_BACKTEST_CLIMA", "").strip()
    if api_rif not in ("nazionale", "nodo") or (
        api_rif == "nodo" and (not clima_env or modo == "neutro")
    ):
        log.error("backtest.bad_api_riferimento", value=api_rif, hint="LIMEN_BACKTEST_CLIMA")
        return 1
    clima = (
        leggi_clima(Path(clima_env))
        if clima_env and (cumulata is not None or api_rif == "nodo")
        else {}
    )
    giorni_api = load_regional_thresholds().api.horizon_days
    configurazione = (
        f"verità {descrivi_verita(precisioni, sorgenti, precisioni_data, tolleranza_ore)}; "
        f"pioggia {pioggia}{f' {modello_emesso} a +{anticipo} h' if anticipo else ''}; "
        f"antecedenti {modo} "
        f"(riferimento {api_rif}); "
        f"sismica {'ShakeMap INGV' if sismica == 'shakemap' else 'spenta'}"
    )
    if scelta_evento:
        configurazione += f"; evento di pioggia {scelta_evento}"
    if sismica == "shakemap":
        configurazione += f" (soglia E {soglie.seismic.pga_min_g:g} g)"
        sp = soglie.seismic.soglia_pioggia
        if sp is not None:
            configurazione += (
                f"; soglia di pioggia ridotta fino al {sp.riduzione_max:.0%} dopo le scosse, "
                f"memoria {sp.memoria_giorni:g} giorni"
            )
    if soglie.cancello_innesco is not None:
        configurazione += (
            f"; cancello d'innesco: senza innesco > {soglie.cancello_innesco.soglia:g} "
            f"il punteggio non supera {soglie.cancello_innesco.tetto:g}"
        )
    if cumulata is not None:
        metro = f"q{clima.get('quantile')}" if clima else "riferimento del database"
        configurazione += (
            f"; innesco cumulata {cumulata.window_hours} h / {metro} del nodo "
            f"({cumulata.modo}, saturazione {cumulata.saturazione})"
        )
        if cumulata.durate_lunghe:
            configurazione += "; e a " + ", ".join(f"{d} h" for d in cumulata.durate_lunghe)
            configurazione += " ciascuna sul riferimento della sua durata (il massimo)"

    from limen.integrations.ingv.shakemap_client import IngvNonDisponibileError

    versione_sfidante = os.getenv("LIMEN_BACKTEST_CHALLENGER", "").strip() or None
    sfidante: ScoringEngine[Any] | None = None
    if versione_sfidante is not None:
        from limen.config.settings import get_settings
        from limen.core.scoring.ml_engine import MLScoringEngine, MLScoringEngineLoadError

        cfg_scoring = get_settings().scoring
        try:
            sfidante = MLScoringEngine.da_versione(
                tracking_uri=cfg_scoring.mlflow_tracking_uri,
                registered_model=cfg_scoring.mlflow_registered_model,
                versione=versione_sfidante,
                thresholds=soglie,
            )
        except MLScoringEngineLoadError as exc:
            log.error("backtest.sfidante.non_caricato", versione=versione_sfidante, error=str(exc))
            return 1
    motore_extra = os.getenv("LIMEN_BACKTEST_ENGINE", "").strip()
    if motore_extra not in ("", "regional"):
        log.error("backtest.bad_engine", value=motore_extra, ammessi=["regional"])
        return 1
    regionale: ScoringEngine[Any] | None = None
    if motore_extra == "regional":
        import yaml

        from limen.config.settings import ScoringEngineKind
        from limen.core.models.hazard import HazardType
        from limen.core.scoring.registry import resolve as resolve_engine

        try:
            regionale = resolve_engine(
                HazardType.LANDSLIDE, ScoringEngineKind.REGIONAL, thresholds=soglie
            )
        except (OSError, ValueError, yaml.YAMLError) as exc:
            # ValidationError è un ValueError: uno YAML regionale rotto si dice
            # e si esce, senza traceback.
            log.error("backtest.regional.non_caricato", error=str(exc))
            return 1
    esiti_v1: list[EsitoBacktest] = []
    esiti_sfidante: list[EsitoBacktest] = []

    try:
        async with lifespan_pool():
            await run_migrations()
            aois = [single_aoi] if single_aoi else await list_aoi_ids()
            if not aois:
                log.warning("backtest.no_aois", note="run `limen seed` first")
                return 0
            correzioni = await landslide_overlay()
            if correzioni.overlays:
                configurazione += f"; {descrivi_correzioni(correzioni)}"

            for aoi_id in aois:
                aoi = await get_aoi(aoi_id)
                if aoi is None:
                    log.warning("backtest.aoi.missing", aoi_id=aoi_id)
                    continue
                bbox = tuple(aoi.bbox.bounds)
                assert len(bbox) == 4

                cells = await fattori_aoi(aoi_id)
                if litologia == "carta":
                    cells = await con_litologia_della_carta(aoi_id, cells)
                api_riferimento = None
                if api_rif == "nodo":
                    mensili = riferimenti_api(clima, aoi_id, giorni=giorni_api)
                    if mensili is None:
                        # Un'AOI senza riferimento misurata col nazionale
                        # mescolerebbe due varianti nello stesso totale.
                        log.error("backtest.clima_api_mancante", aoi_id=aoi_id)
                        return 1
                    api_riferimento = api_per_cella(cells, mensili)
                if cumulata is not None and clima:
                    riferimenti = riferimenti_aoi(clima, aoi_id, ore=cumulata.window_hours)
                    if riferimenti is None:
                        log.warning("backtest.clima_mancante", aoi_id=aoi_id)
                    else:
                        cells = con_riferimento(cells, riferimenti)
                    for durata in cumulata.durate_lunghe:
                        lunghi = riferimenti_durata(clima, aoi_id, ore=durata)
                        if lunghi is None:
                            log.warning("backtest.clima_durata_mancante", aoi_id=aoi_id, ore=durata)
                        else:
                            cells = con_riferimento_lungo(cells, durata, lunghi)
                truth, senza_ora = await _fetch_truth_events(
                    aoi_id,
                    start=start,
                    end=end,
                    precisioni=precisioni,
                    sorgenti=sorgenti,
                    precisioni_data=precisioni_data,
                    overlay=correzioni,
                )
                tolleranza = dict.fromkeys(senza_ora, tolleranza_ore) if tolleranza_ore else None
                nodes = build_rain_nodes(bbox, spacing=node_deg)
                antecedenti: list[Antecedenti | None] | None = None
                if modo == "neutro":
                    node_rainfall = await _fetch_rainfall_grid(
                        nodes=nodes, start=start, end=end, model=rain_model
                    )
                else:
                    misurata: dict[datetime, list[float | None]] | None = None
                    if archivio is not None:
                        misurata = archivio.oraria(nodes, start - timedelta(days=31), end)
                        if not radar_ha_misurato(misurata):
                            # Senza un'ora misurata ogni ora resta del modello:
                            # il report direbbe «radar» misurando ERA5 (#712).
                            log.error("backtest.radar_vuoto", aoi_id=aoi_id, pioggia=pioggia)
                            return 1
                    elif pioggia == "pluviometri":
                        from limen.integrations.arpa_lombardia import pluviometri
                        from limen.integrations.meteotrentino import (
                            pluviometri as pluviometri_trentino,
                        )

                        lettore = (
                            pluviometri_trentino.oraria
                            if aoi_id == "it-trentino-alto-adige"
                            else pluviometri.oraria
                        )
                        misurata = await lettore(
                            nodes,
                            start - timedelta(days=31),
                            end,
                            raggio_km=float(os.getenv("LIMEN_BACKTEST_PLUVIOMETRI_KM", "5")),
                            bbox=(bbox[0], bbox[1], bbox[2], bbox[3]),
                        )
                        if not misurata:
                            # Nessun pluviometro letto: il report direbbe
                            # «pluviometri» su una pioggia tutta del modello.
                            log.error("backtest.pluviometri_assenti", aoi_id=aoi_id)
                            return 1
                    emessa: dict[datetime, list[float | None]] | None = None
                    if pioggia == "emessa":
                        from limen.cli.pioggia_emessa import (
                            PioggiaEmessaError,
                            nodi_ifs,
                            pioggia_per_ora,
                            serie_emesse,
                        )

                        ifs, indice = nodi_ifs(nodes)
                        dal = start - timedelta(hours=24)
                        try:
                            risposta = await serie_emesse(
                                ifs,
                                dal,
                                end,
                                modello=modello_emesso,
                                cartella=radice_dati() / "archivio" / "openmeteo-emessa",
                            )
                            emessa = pioggia_per_ora(
                                risposta, indice, anticipo=anticipo, inizio=dal, fine=end
                            )
                        except PioggiaEmessaError as exc:
                            log.error(
                                "backtest.pioggia_emessa_mancante", aoi_id=aoi_id, error=str(exc)
                            )
                            return 1
                    per_nodo: list[Antecedenti | None] = []

                    def trasforma(
                        primo: int,
                        grezzo: list[list[WeatherSample]],
                        misurata: dict[datetime, list[float | None]] | None = misurata,
                        emessa: dict[datetime, list[float | None]] | None = emessa,
                        per_nodo: list[Antecedenti | None] = per_nodo,
                    ) -> list[list[WeatherSample]]:
                        from limen.integrations.dpc.merging_archive import pioggia_dal_radar

                        if misurata is not None:
                            grezzo = pioggia_dal_radar(grezzo, _fetta(misurata, primo, len(grezzo)))
                        if modo == "nodo":
                            # Gli antecedenti, in esercizio, sono osservati:
                            # con la pioggia emessa restano della rianalisi.
                            per_nodo.extend(Antecedenti.da_serie(serie) for serie in grezzo)
                        if emessa is not None:
                            grezzo = pioggia_dal_radar(grezzo, _fetta(emessa, primo, len(grezzo)))
                        return grezzo

                    # Trenta giorni prima della finestra: la pioggia antecedente
                    # del primo istante deve già esistere.
                    node_rainfall = await _pioggia_compatta(
                        nodes,
                        inizio=start - timedelta(days=31),
                        fine=end,
                        model=rain_model,
                        with_soil=True,
                        trasforma=trasforma,
                    )
                    if modo == "nodo":
                        antecedenti = per_nodo
                    else:
                        antecedenti = [
                            await _antecedenti_regione(aoi_id, bbox, start, end, model=rain_model)
                        ]
                    if not suolo_misurato(antecedenti):
                        log.warning(
                            "backtest.suolo.non_misurato",
                            aoi_id=aoi_id,
                            rain_model=rain_model or "default",
                        )
                if not rain_was_measured(node_rainfall):
                    # Zero millimetres on every node for the whole window is
                    # not weather, it is a model the archive does not serve.
                    # Scoring on it measures the static half of the engine
                    # and reports it as the whole.
                    log.error(
                        "backtest.rainfall.empty",
                        aoi_id=aoi_id,
                        rain_model=rain_model or "default",
                        nodes=len(nodes),
                    )
                    return 1
                log.info(
                    "backtest.aoi.loaded",
                    aoi_id=aoi_id,
                    cells=len(cells),
                    truth_events=len(truth),
                    configurazione=configurazione,
                    rain_model=rain_model or "era5",
                    antecedent=modo,
                    rain_nodes=len(nodes),
                    rain_samples=sum(len(s.mm) for s in node_rainfall),
                )

                scosse = (
                    await scosse_storiche(
                        cells,
                        bbox=(bbox[0], bbox[1], bbox[2], bbox[3]),
                        start=start,
                        end=end,
                        seismic=soglie.seismic,
                        cache=cache_shakemap,
                    )
                    if sismica == "shakemap"
                    else None
                )
                metrics = _evaluate(
                    aoi_id=aoi_id,
                    cells=cells,
                    nodes=nodes,
                    node_rainfall=node_rainfall,
                    truth=truth,
                    start=start,
                    end=end,
                    alert_level=alert_level,
                    lead_max_hours=lead_max,
                    tolleranza=tolleranza,
                    antecedenti=antecedenti,
                    configurazione=configurazione,
                    scosse=scosse,
                    cella_comune=await _fetch_cella_comune(aoi_id),
                    api_riferimento=api_riferimento,
                    thresholds=soglie,
                )
                log.info(
                    "backtest.aoi.done",
                    aoi_id=metrics.aoi_id,
                    hit_rate=metrics.hit_rate,
                    far=metrics.far,
                    mean_lead_hours=metrics.mean_lead_hours,
                    report=str(metrics.report_path),
                )
                esiti_v1.append(metrics.esito())
                if sfidante is not None:
                    m_sf = _evaluate(
                        aoi_id=aoi_id,
                        cells=cells,
                        nodes=nodes,
                        node_rainfall=node_rainfall,
                        truth=truth,
                        start=start,
                        end=end,
                        alert_level=alert_level,
                        lead_max_hours=lead_max,
                        tolleranza=tolleranza,
                        antecedenti=antecedenti,
                        configurazione=configurazione,
                        scosse=scosse,
                        api_riferimento=api_riferimento,
                        cella_comune=await _fetch_cella_comune(aoi_id),
                        thresholds=soglie,
                        engine=sfidante,
                        carico=metrics.esito().quota_allertate,
                        motore=f"sfidante v{versione_sfidante}",
                    )
                    log.info(
                        "backtest.sfidante.done",
                        aoi_id=aoi_id,
                        hit_rate=m_sf.hit_rate,
                        far=m_sf.far,
                        mean_lead_hours=m_sf.mean_lead_hours,
                        report=str(m_sf.report_path),
                    )
                    esiti_sfidante.append(m_sf.esito())
                if regionale is not None:
                    m_rg = _evaluate(
                        aoi_id=aoi_id,
                        cells=cells,
                        nodes=nodes,
                        node_rainfall=node_rainfall,
                        truth=truth,
                        start=start,
                        end=end,
                        alert_level=alert_level,
                        lead_max_hours=lead_max,
                        tolleranza=tolleranza,
                        antecedenti=antecedenti,
                        configurazione=configurazione,
                        scosse=scosse,
                        api_riferimento=api_riferimento,
                        cella_comune=await _fetch_cella_comune(aoi_id),
                        thresholds=soglie,
                        engine=regionale,
                        motore="regional",
                    )
                    log.info(
                        "backtest.regional.done",
                        aoi_id=aoi_id,
                        hit_rate=m_rg.hit_rate,
                        far=m_rg.far,
                        mean_lead_hours=m_rg.mean_lead_hours,
                        report=str(m_rg.report_path),
                    )
            if sfidante is not None and versione_sfidante is not None and esiti_sfidante:
                from limen.config.settings import get_settings

                impostazioni = get_settings()
                registra_esito(
                    finestra=f"{start.isoformat()}/{end.isoformat()}",
                    aoi=[str(a) for a in aois],
                    tracking_uri=impostazioni.scoring.mlflow_tracking_uri,
                    registered_model=impostazioni.scoring.mlflow_registered_model,
                    versione=versione_sfidante,
                    sfidante=unisci(esiti_sfidante),
                    campione=unisci(esiti_v1),
                    settings=impostazioni,
                )
    except IngvNonDisponibileError as exc:
        log.error("backtest.sismica.non_disponibile", error=str(exc))
        return 1
    finally:
        await SharedHttpClient.aclose()
    return 0


def main() -> int:
    import asyncio

    return asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
