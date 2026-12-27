"""``limen`` console entry point — subcommand dispatcher.

Usage:
    limen migrate            Apply pending SQL migrations.
    limen seed               Apply migrations and seed Puglia/Basilicata AOIs + grids.
    limen bootstrap-static   Populate cell_static_factors (one-shot) for every seeded AOI.
    limen build-graph        Grafo di drenaggio per cella dal DTM, idempotente (#831).
    limen measure-graph      AUC dei segnali a monte dal grafo, sola lettura (#831).
    limen calibrate          Precompute s_static + per-AOI norm stats; run S vs ISPRA gate.
    limen backtest           Replay a historical window and emit a §2.5 metrics report.
    limen backtest-flood     Replay Copernicus EMS flood perimeters (#64).
    limen backtest-coseismic ShakeMap shaking vs earthquake-triggered landslides.
    limen ingest-events      Dated event catalogue: --hazard landslide|flood.
    limen ems-sentinel1      Sentinel-1 / EMS label pairs for flood ML (CDSE, PU budget).
    limen satellite-images   Sentinel photos before/after an event (CDSE, PU budget).
    limen ems-verdicts       Radar verdicts on EMS maps (copernicus-ems reports) → DB.
    limen ems-pai-compare    Acqua osservata EMS per classe idraulica ISPRA, sola lettura (#713).
    limen cycle              Punteggi e previsione in pari, poi termina.
    limen export-demo        La fotografia dei dati per la demo statica.
    limen record-verification Fact check: un evento verificato entra nel registro (074).
    limen radar-event-report Il radar DPC di un evento verificato, in quattro file (#643).
    limen verifications-report Eventi verificati contro le previsioni, col tasso di base.
    limen truth-catalog      Il catalogo degli eventi veri, versionato, con i periodi (#825).
    limen gfm-coverage       Che cosa vede Copernicus GFM sui casi EMS, senza rete (#1071).
    limen benchmark          Champion e sfidanti sullo stesso protocollo, comune-giorno (#826).
    limen eo-quality-report  Recall e AUC divise per qualità delle evidenze satellitari (#830).
    limen susceptibility-validate Suscettibilità senza IFFI contro S, a blocchi spaziali (#815).
    limen susceptibility-lab S di produzione contro frequency ratio, per affidabilità IFFI (#824).
    limen analogs            Gli analoghi storici di un comune o di una cella, JSON (#829).
    limen case-report        La piena dell'Isarco del 2021 da uno snapshot, senza rete (#1075).
    limen failure-report     Perché un evento è stato mancato, dal breakdown; sola lettura (#832).
    limen data-quality       Job fermi o falliti e celle non misurate, in parole (#421).
    limen glofas-thresholds  Soglie GloFAS dei periodi di ritorno per nodo (#522).
    limen glofas-skill       Skill delle previsioni GloFAS per anticipo, a frammenti EWDS (#808).
    limen glofas-canary      L'EWDS accetta ancora la richiesta GloFAS della produzione? (#808)
    limen source-canary      Le fonti che tengono ferme delle issue (EEA, CLMS) sono tornate?
    limen collect-events     Gli eventi della stampa, dai titoli al registro (#347).
    limen import-events      Gli eventi datati di un ente (CSV o GeoJSON) nel registro (#509).
    limen lead-time          Quanto prima Limen ha visto un evento, in JSON.
    limen bulletin-check     Un evento contro Limen e il bollettino del giorno prima, in JSON.
    limen forecast-vs-bulletin  Eventi veri contro Limen e il bollettino: il rapporto (#1054).
    limen checks             I controlli sulle previsioni e che cosa aspettano (#1048).
    limen disagreements      Perché Limen ha sbagliato, caso per caso, sola lettura (#1055).
    limen region-text        I testi delle regioni scritti da Claude: list | context | save.
    limen sensor             Registro dei sensori dei cittadini: approve, revoke (#253).
    limen measure            AUC e osservate/attese di una feature per cella (#480).
    limen measure-crop-burning I roghi agricoli anticipano gli incendi? Sola lettura (#714).
    limen archive-report     Un report di misura e la sua provenienza in docs/misure (#481).
    limen lab                Il laboratorio: coda di esperimenti, corse, decisioni (#834).
    limen data               Dati statici, scaricati dal worker: status | download (#402).
    limen backup             Backup dello stato fuori dal server; `list` li elenca (#304).
    limen restore            Ripristina un backup (`--confirm`: sovrascrive il database).
    limen static-snapshot    Fattori per cella senza raster: export|import|list|package (#406).
    limen radar-archive      Salva il radar DPC «Merging» prima che il DPC lo perda.
    limen measure-radar      Copertura, bollettini, qualità e ore dell'archivio «Merging».
    limen fwi-rain           Rifà la catena FWI con la pioggia misurata dal DPC.
    limen rain-gauges-sync   Archivio orario dei pluviometri regionali per le zone franose.
    limen ingest-fire-history FIRMS country archive (2000+), fire_density + truth set.
    limen worldcover-sync    ESA WorldCover sull'Italia, la terra che firms_client.trust legge.
    limen effis-sync         Perimetri di area bruciata EFFIS: truth set del backtest incendio.
    limen fire-registries    Catasti regionali degli incendi: verità degli incendi piccoli (#498).
    limen monitor-once       Run the MAF landslide workflow once for an AOI.
    limen forecast           Predictive run at now+H hours (forecast rain, no persistence).
    limen firms-sync         Ingest NASA FIRMS active-fire hotspots (FIRMS_MAP_KEY).
    limen exposure-sync      Residenti in aree a pericolo frana/alluvione per comune (ISPRA).
    limen geodata-sync       Gli shapefile di GeoServer: IFFI, PAI, idraulica, ISTAT, CORINE, …
    limen load-vectors       IFFI, PAI, idraulica e comuni in Limen, senza GeoServer (#426).
    limen imperviousness-fetch CLMS sealed-soil raster: 2024 (WEkEO account) or 2018 (EEA).
    limen hrl-samples        Campioni HRL 2018/2021/2024 da WEkEO, solo ricerca (#1060).
    limen hrl-compare        HRL 2021 contro 2024 e contro ISPRA, sui campioni (#1060).
    limen soil-landslides    Il suolo sigillato aiuta a dire dove frana? Sola misura (#1061).
    limen water-wetness-fetch Scarica l'HRL WaterWetness 2018 (EEA, aperto, #420).
    limen fetch-static       Sorgenti statiche pubbliche, verificate con il manifest (#305).
    limen review-alerts      Sampled manual-review checklist for the alert FAR protocol.
    limen faithfulness-review Revisore serale: le spiegazioni dell'AI sono fedeli ai dati?
    limen serve              Start the FastAPI HTTP server (uvicorn on :8080).
    limen worker             Batch process: scheduler + IoT, no HTTP.
    limen llm-check          Probe the inference engine: model + latency per agent role.
    limen weather-check      Il meteo che ogni consumatore chiede risponde con serie non vuote?
    limen weather-profile    Profilo meteo in uso, e il cancello (check) prima di autonomous.
    limen weather-archive    Archivia la pioggia delle corse emesse (run=) dall'istanza propria.
    limen weather-equivalence Due fonti meteo sugli stessi nodi: metriche, classi, GO/NO-GO.
    limen weather-skill      Skill della pioggia per modello e anticipo contro il «Merging» DPC.
    limen llm-spend          Token e spesa su Claude del mese, contro il tetto mensile.
    limen train              Extract training samples and train the V2 ML model (MLflow).
    limen shadow-report      Champion vs ML-challenger comparison over the shadow window.
    limen report build       Generate the static HTML risk report once (idempotent).
    limen --help             Show this help.

I vecchi nomi italiani dei comandi, dei sottocomandi e delle opzioni restano
alias nascosti (``limen.core.command_names``): funzionano, non compaiono
nell'``--help`` e loggano ``cli.deprecated_alias`` con il nome nuovo.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Coroutine
from datetime import date
from pathlib import Path
from typing import Any

from limen import __version__
from limen.cli import weather_profile as _wp
from limen.cli.active_health import run as _run_active_health
from limen.cli.analogs import build_subparser as _build_analogs_subparser
from limen.cli.analogs import run as _run_analogs
from limen.cli.anticipo import run as _run_anticipo
from limen.cli.archivia_report import build_subparser as _build_archivia_subparser
from limen.cli.archivia_report import run as _run_archivia
from limen.cli.backtest import run as _run_backtest
from limen.cli.backtest_cosismico import run as _run_backtest_cosismico
from limen.cli.backtest_flood import run as _run_backtest_flood
from limen.cli.backtest_wildfire import run as _run_backtest_wildfire
from limen.cli.backup import build_subparser as _build_backup_subparser
from limen.cli.backup import run as _run_backup
from limen.cli.benchmark import run as _run_benchmark
from limen.cli.bootstrap_static import FORCE_ENV as BOOTSTRAP_FORCE_ENV
from limen.cli.bootstrap_static import run as _run_bootstrap_static
from limen.cli.build_graph import build_subparser as _build_graph_subparser
from limen.cli.build_graph import run as _run_build_graph
from limen.cli.calibrate import run as _run_calibrate
from limen.cli.campaign_report import run as _run_campaign_report
from limen.cli.carica_vettori import FORZA_ENV as VETTORI_FORZA_ENV
from limen.cli.carica_vettori import run as _run_carica_vettori
from limen.cli.case_report import run as _run_case_report
from limen.cli.catalogo_verita import run as _run_catalogo_verita
from limen.cli.catasti_incendi import run as _run_catasti_incendi
from limen.cli.clima_pioggia import run as _run_clima_pioggia
from limen.cli.data_status import run as _run_data_status
from limen.cli.dati import build_subparser as _build_dati_subparser
from limen.cli.dati import run as _run_dati
from limen.cli.dpc_bollettini import run as _run_dpc_bollettini
from limen.cli.effis_sync import run as _run_effis_sync
from limen.cli.ems_confronto_pai import build_subparser as _build_ems_pai_subparser
from limen.cli.ems_confronto_pai import run as _run_ems_pai
from limen.cli.ems_verdetti import run as _run_ems_verdetti
from limen.cli.eo_quality_report import run as _run_eo_quality_report
from limen.cli.esposizione_sync import run as _run_esposizione_sync
from limen.cli.failure_report import run as _run_failure_report
from limen.cli.fedelta_racconti import run as _run_fedelta_racconti
from limen.cli.fetch_static import run as _run_fetch_static
from limen.cli.firms_sync import run as _run_firms_sync
from limen.cli.forecast import run as _run_forecast
from limen.cli.forecast_history import run as _run_forecast_history
from limen.cli.fwi_backfill import run as _run_fwi_backfill
from limen.cli.fwi_climatology import run as _run_fwi_climatology
from limen.cli.fwi_confronto import run as _run_fwi_confronto
from limen.cli.fwi_pioggia import run as _run_fwi_pioggia
from limen.cli.geodati_sync import run as _run_geodati_sync
from limen.cli.geoserver_sync import RIGOROSO_ENV as GEOSERVER_SYNC_RIGOROSO_ENV
from limen.cli.geoserver_sync import run as _run_geoserver_sync
from limen.cli.gfm_coverage import run as _run_gfm_coverage
from limen.cli.glofas_canary import run as _run_glofas_canary
from limen.cli.glofas_ewds import run as _run_glofas_ewds
from limen.cli.glofas_riferimenti import run as _run_glofas_riferimenti
from limen.cli.glofas_skill import run as _run_glofas_skill
from limen.cli.glofas_soglie import run as _run_glofas_soglie
from limen.cli.hrl_compare import run as _run_hrl_compare
from limen.cli.hrl_samples import run as _run_hrl_samples
from limen.cli.idrometri_misura import run as _run_idrometri_misura
from limen.cli.imperviousness_fetch import run as _run_imperviousness_fetch
from limen.cli.ingest_events import run as _run_ingest_events
from limen.cli.ingest_fire_history import run as _run_ingest_fire_history
from limen.cli.ingest_kb import run as _run_ingest_kb
from limen.cli.ingv_sync import run as _run_ingv_sync
from limen.cli.jobs import run as _run_jobs
from limen.cli.lab import aggiungi_parser as aggiungi_parser_lab
from limen.cli.lab import run as _run_lab
from limen.cli.llm_check import run as _run_llm_check
from limen.cli.llm_spesa import run as _run_llm_spesa
from limen.cli.mcp_serve import run as _run_mcp_serve
from limen.cli.mcp_serve import trasporto as trasporto_mcp
from limen.cli.measure_graph import build_subparser as _build_measure_graph_subparser
from limen.cli.measure_graph import run as _run_measure_graph
from limen.cli.migrate import run as _run_migrate
from limen.cli.misura import build_subparser as _build_misura_subparser
from limen.cli.misura import run as _run_misura
from limen.cli.misura_coltivi import build_subparser as _build_misura_coltivi_subparser
from limen.cli.misura_coltivi import run as _run_misura_coltivi
from limen.cli.misura_innesco import run as _run_misura_innesco
from limen.cli.misura_radar import run as _run_misura_radar
from limen.cli.misura_soglia_radar import run as _run_misura_soglia_radar
from limen.cli.misura_swi import run as _run_misura_swi
from limen.cli.monitor_once import run as _run_monitor_once
from limen.cli.partitions import run as _run_partitions
from limen.cli.planner_report import run as _run_planner_report
from limen.cli.production_check import run as _run_production_check
from limen.cli.prospective_shadow import run as _run_prospective_shadow
from limen.cli.qualita_dati import run as _run_qualita_dati
from limen.cli.raccolta_eventi import run as _run_raccolta_eventi
from limen.cli.radar_archivio import run as _run_radar_archivio
from limen.cli.rain_climatology import run as _run_rain_climatology
from limen.cli.rain_ensemble import run_fetch as _run_rain_ens_fetch
from limen.cli.rain_ensemble import run_train as _run_rain_ens_train
from limen.cli.registra_verifica import run as _run_registra_verifica
from limen.cli.report import run as _run_report_build
from limen.cli.review_alerts import run as _run_review_alerts
from limen.cli.seed import run as _run_seed
from limen.cli.seed_comuni import run as _run_seed_comuni
from limen.cli.sensore import build_subparser as _build_sensore_subparser
from limen.cli.sensore import run as _run_sensore
from limen.cli.server import run as _run_server
from limen.cli.shadow_report import run as _run_shadow_report
from limen.cli.soil_landslides import run as _run_soil_landslides
from limen.cli.source_canary import run as _run_source_canary
from limen.cli.static_snapshot import build_subparser as _build_static_snapshot_subparser
from limen.cli.static_snapshot import run as _run_static_snapshot
from limen.cli.susceptibility_lab import run as _run_susceptibility_lab
from limen.cli.susceptibility_validate import run as _run_susceptibility_validate
from limen.cli.sync_egms import run as _run_sync_egms
from limen.cli.train import run as _run_train
from limen.cli.truth_audit import run as _run_truth_audit
from limen.cli.tune_alert_rule import run as _run_tune_alert_rule
from limen.cli.verifiche_report import run as _run_verifiche_report
from limen.cli.water_wetness_fetch import run as _run_water_wetness_fetch
from limen.cli.weather_archive import run as _run_weather_archive
from limen.cli.weather_check import run as _run_weather_check
from limen.cli.weather_equivalence import COMPARES as _WE_COMPARES
from limen.cli.weather_equivalence import lab_exit as _we_exit
from limen.cli.weather_equivalence import options as _we_options
from limen.cli.weather_equivalence import run as _run_weather_equivalence
from limen.cli.weather_skill import run as _run_weather_skill
from limen.cli.worker import run as _run_worker
from limen.cli.worldcover_sync import run as _run_worldcover_sync
from limen.config.settings import ENV_FILES, get_settings
from limen.core.command_names import translate_argv, translate_env
from limen.core.logging import configure_logging, get_logger
from limen.core.models.hazard import HazardType
from limen.integrations.pluviometri_sync import run as _run_pluviometri_sync
from limen.report.verify import run as _run_verify

Runner = Callable[[], Coroutine[Any, Any, int]]

log = get_logger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="limen",
        description="Limen — landslide, flood and wildfire risk monitoring CLI",
    )
    parser.add_argument("--version", action="version", version=f"limen {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="apply pending SQL migrations")
    sub.add_parser(
        "data-status",
        help="report which per-cell static layers are loaded and what gates the rest",
    )
    sub.add_parser(
        "review-alerts",
        help="checklist markdown per la verifica manuale di un campione di alert (#59)",
    )
    sub.add_parser(
        "faithfulness-review",
        help="rilegge un campione di spiegazioni dell'AI e controlla che siano fedeli ai dati",
    )
    sub.add_parser(
        "imperviousness-fetch",
        help="scarica il raster CLMS del suolo sigillato dal servizio pubblico EEA",
    )
    sub.add_parser(
        "hrl-samples",
        help="scarica da WEkEO i campioni HRL di Milano, Bologna e Daunia (#1060)",
    )
    sub.add_parser(
        "hrl-compare",
        help="confronta i campioni HRL 2021 e 2024 fra loro e con ISPRA (#1060)",
    )
    sub.add_parser(
        "soil-landslides",
        help="misura: il suolo sigillato aiuta a dire dove frana? (#1061)",
    )
    sub.add_parser(
        "water-wetness-fetch",
        help="scarica l'HRL WaterWetness 2018 dal servizio pubblico EEA (#420)",
    )
    sub.add_parser(
        "fetch-static",
        help="scarica le sorgenti statiche pubbliche e le verifica con il manifest (#305)",
    )
    sub.add_parser(
        "glofas-references",
        help="calcola la portata ordinaria dei nodi GloFAS che ancora non ce l'hanno",
    )
    sub.add_parser(
        "glofas-ewds",
        help="misura: la portata ordinaria di Open-Meteo contro lo storico GloFAS EWDS (#448)",
    )
    sub.add_parser(
        "measure-river-gauges",
        help="misura: gli idrometri Arpae separano i giorni di piena EMS? (#501)",
    )
    sub.add_parser(
        "measure-radar",
        help="misura: copertura, bollettini, qualità e ore dell'archivio «Merging» (#625-#629; "
        "RADAR_ARCHIVE__CARTELLA, LIMEN_RADAR_FROM / _TO / _MEASURES)",
    )
    sub.add_parser(
        "measure-trigger",
        help="misura: caine, cumulata 24 h e cumulata relativa al nodo a parità di carico "
        "sulle dodici finestre della #122 (#676; vuole `limen rain-accumulation-climatology`)",
    )
    sub.add_parser(
        "measure-radar-threshold",
        help="misura: la soglia dei pluviometri sulla pioggia del radar storico, frane datate "
        "contro momenti ordinari (#677; vuole lo Zarr di `dpc-radar init --history`)",
    )
    sub.add_parser(
        "measure-swi",
        help="misura: l'SWI 1 km Copernicus separa i giorni di frana? (#507, protocollo #282)",
    )
    sub.add_parser(
        "partitions",
        help="create the upcoming daily partitions of the hot tables and report their state",
    )
    sub.add_parser("seed", help="apply migrations and seed AOIs + grids")
    sub.add_parser(
        "seed-municipalities",
        help="import ISTAT comune boundaries + tag cells (needs GEOSERVER_SOURCE__DB_DSN)",
    )
    bootstrap = sub.add_parser(
        "bootstrap-static",
        help="populate cell_static_factors (IFFI density, distance, PAI) for every seeded AOI",
    )
    bootstrap.add_argument(
        "--force",
        action="store_true",
        help=(
            "ricalcola ogni passo anche se la sorgente non è cambiata "
            f"(equivale a {BOOTSTRAP_FORCE_ENV}=1)"
        ),
    )
    sub.add_parser(
        "effis-sync",
        help="scarica i perimetri di area bruciata EFFIS per ogni AOI (truth set incendio)",
    )
    sub.add_parser(
        "rain-gauges-sync",
        help="archivio orario dei pluviometri regionali per le zone franose "
        "(LIMEN_RAIN_GAUGES_ALL=1: tutto lo storico in una volta)",
    )
    sub.add_parser(
        "worldcover-sync",
        help="ESA WorldCover sull'Italia nell'init (~1,3 GB una volta): la terra di firms trust",
    )
    sub.add_parser(
        "fire-registries",
        help="catasti regionali degli incendi (Basilicata, Sardegna, E-R): verità del backtest",
    )
    sub.add_parser(
        "calibrate",
        help="precompute s_static + per-AOI norm stats; emit calibration report",
    )
    sub.add_parser(
        "backtest",
        help="replay a historical window and write a §2.5 metrics report",
    )
    backtest_flood = sub.add_parser(
        "backtest-flood",
        help=(
            "replay Copernicus EMS flood perimeters "
            "(env: LIMEN_BACKTEST_FLOOD_AOI / _START / _END / _LEVEL / _MODE)"
        ),
    )
    backtest_flood.add_argument(
        "--hrl-input",
        type=Path,
        help="read-only experimental HRL replay from frozen local JSON (no DB or HTTP)",
    )
    sub.add_parser(
        "backtest-wildfire",
        help=(
            "replay the FWI chain against EFFIS burnt-area perimeters "
            "(env: LIMEN_BACKTEST_WILDFIRE_AOI / _START / _END / _LEVEL)"
        ),
    )
    sub.add_parser(
        "backtest-coseismic",
        help=(
            "ShakeMap shaking against earthquake-triggered landslide inventories "
            "(env: LIMEN_BACKTEST_COSEISMIC=id=path,... / _CACHE)"
        ),
    )
    sub.add_parser(
        "ingv-sync",
        help=(
            "INGV earthquakes + per-cell shaking from the ShakeMaps (#284) "
            "(env: LIMEN_INGV_DAYS / LIMEN_INGV_MAGNITUDE)"
        ),
    )
    dpc = sub.add_parser(
        "dpc-bulletins",
        help="import the latest national alert bulletin of the Protezione Civile (DPC); "
        "with --archive the past ones too, one per issue (#1058)",
    )
    dpc.add_argument("--archive", dest="archivio", action="store_true")
    dpc.add_argument(
        "--from",
        dest="dal",
        type=date.fromisoformat,
        help="default: un giorno prima delle previsioni",
    )
    dpc.add_argument("--to", dest="al", type=date.fromisoformat, help="default: oggi")
    sub.add_parser(
        "rain-ensemble-fetch",
        help=(
            "collect multi-model 72h rain forecasts and ERA5 rain for the ensemble "
            "corrector, a batch at a time (env: LIMEN_RAIN_ENS_*)"
        ),
    )
    sub.add_parser(
        "rain-ensemble-train",
        help="train and evaluate the multi-model rain corrector with spatial-block CV",
    )
    sub.add_parser(
        "rain-climatology",
        help=(
            "72-hour rainfall distribution per flood node from the ERA5 archive "
            "(env: LIMEN_RAIN_CLIM_YEARS / LIMEN_RAIN_CLIM_AOI)"
        ),
    )
    sub.add_parser(
        "fwi-climatology",
        help=(
            "FWI distribution per weather node and month from the ERA5 archive "
            "(env: LIMEN_FWI_CLIM_YEARS / LIMEN_FWI_CLIM_AOI / LIMEN_FWI_CLIM_FORCE)"
        ),
    )
    sub.add_parser(
        "fwi-compare",
        help=(
            "compare our FWI chain with the official Copernicus one, EWDS + EFFIS "
            "(env: LIMEN_FWI_COMPARE_START / _END / _SOURCE)"
        ),
    )
    sub.add_parser(
        "rain-accumulation-climatology",
        help=(
            "per-node climatology of the rolling rain accumulation, for the landslide "
            "backtest (env: LIMEN_RAIN_ACC_AOI / _FILE / _FROM / _TO / _HOURS / _QUANTILE)"
        ),
    )
    sub.add_parser(
        "fwi-backfill",
        help=(
            "rebuild the recursive FWI chain from the ERA5 archive "
            "(env: LIMEN_FWI_AOI / LIMEN_FWI_DAYS)"
        ),
    )
    sub.add_parser(
        "monitor-once",
        help="run the MAF workflow once (set LIMEN_MONITOR_AOI to target a single AOI)",
    )
    sub.add_parser(
        "forecast",
        help="predictive risk run at now+H hours (LIMEN_FORECAST_AOI / _HOURS / _CELL_LIMIT)",
    )
    sub.add_parser(
        "serve",
        help="start the FastAPI HTTP server (uvicorn on API__HOST:API__PORT, default :8080)",
    )
    llm_check = sub.add_parser(
        "llm-check",
        help="probe the inference engine per agent role (model, timeout, latency)",
    )
    llm_check.add_argument(
        "--capabilities",
        dest="capacita",
        action="store_true",
        help="also measure JSON mode and tool calling per local gateway model (#878)",
    )
    weather_check = sub.add_parser(
        "weather-check",
        help="canary meteo: ogni consumatore riceve serie non nulle? (exit 1 se no, #862)",
    )
    weather_check.add_argument(
        "--base-url",
        default=None,
        help="sonda tutto su questa istanza Open-Meteo (es. http://127.0.0.1:8085); "
        "senza, gli URL che il codice usa",
    )
    weather_profile = sub.add_parser(
        "weather-profile",
        help="profilo meteo: status, o check (il canary che ammette autonomous) (#862)",
    )
    weather_profile.add_argument("action", choices=["status", "check"])
    weather_profile.add_argument(
        "--base-url",
        default=None,
        help="con check, l'istanza da sondare (es. http://127.0.0.1:8085 dall'host); "
        "senza, OPENMETEO__INSTANCE_URL",
    )
    weather_archive = sub.add_parser(
        "weather-archive",
        help="archivia la pioggia delle corse emesse dall'istanza Open-Meteo propria (#855)",
    )
    weather_archive.add_argument(
        "--base-url",
        default=None,
        help="istanza Open-Meteo (es. http://127.0.0.1:8085); senza, quella del profilo",
    )
    weather_archive.add_argument(
        "--lookback-hours",
        type=int,
        default=None,
        help="quanto indietro cercare corse mancanti (default "
        "OPENMETEO__RUN_ARCHIVE_LOOKBACK_HOURS; ~2200 per recuperare il bucket)",
    )
    weather_archive.add_argument(
        "--prune",
        action="store_true",
        help="togli le corse oltre OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS invece di archiviare",
    )
    weather_archive.add_argument(
        "--dry-run", action="store_true", help="con --prune, elenca senza togliere"
    )
    sub.add_parser(
        "susceptibility-validate",
        help="la suscettibilità senza IFFI di limen-core contro la S di produzione: AUC a "
        "blocchi spaziali, ROC, rango, classi; misura soltanto (env: LIMEN_SUSCEPTIBILITY_AOI / "
        "_TRUTH / _BLOCK_M / _FOLDS / _BUFFER_BLOCKS / _SAVE) (#815)",
    )
    sub.add_parser(
        "weather-skill",
        help="skill della pioggia prevista per modello e anticipo (+24/+48/+72 h) contro il "
        "«Merging» DPC (ERA5 dove manca): bias, MAE, POD/FAR/CSI, FSS, spread-skill; misura "
        "soltanto (env: LIMEN_WEATHER_SKILL_START / _END / _REFERENCE / _FORECASTS / "
        "_API_NODES) (#827)",
    )
    weather_eq = sub.add_parser(
        "weather-equivalence",
        help="confronta due fonti meteo sugli stessi nodi e ore: metriche, classi che "
        "cambierebbero, GO/NO-GO contro config/weather_equivalence.yaml (#860); misura soltanto",
    )
    weather_eq.add_argument(
        "--compare",
        default=None,
        choices=_WE_COMPARES,
        help="obbligatorio; senza, LIMEN_WEATHER_EQUIVALENCE_COMPARE (il laboratorio, "
        "dove LIMEN_WEATHER_EQUIVALENCE_EXIT=report fa uscire con 0 anche NO-GO e "
        "INCONCLUSIVE; con --compare quella variabile è ignorata)",
    )
    weather_eq.add_argument(
        "--aoi",
        default=None,
        help="legge in sola lettura il terreno delle celle e calcola le classi che cambiano",
    )
    weather_eq.add_argument(
        "--nodes", type=int, default=None, help="nodi campionati (default sampling.nodes)"
    )
    weather_eq.add_argument(
        "--instance-url",
        default=None,
        help="radice dell'istanza Open-Meteo (es. http://127.0.0.1:8085); "
        "senza, OPENMETEO__INSTANCE_URL",
    )
    weather_eq.add_argument(
        "--endpoint",
        choices=["forecast", "archive"],
        default=None,
        help="con public-instance, quale endpoint confrontare",
    )
    weather_eq.add_argument("--model", default=None, help="modello Open-Meteo da nominare")
    weather_eq.add_argument(
        "--run", default=None, help="con instance-archive, la corsa (default l'ultima archiviata)"
    )
    weather_eq.add_argument("--start", default=None, help="inizio della finestra d'archivio (UTC)")
    weather_eq.add_argument("--end", default=None, help="fine della finestra d'archivio (UTC)")
    weather_eq.add_argument(
        "--config", default=None, type=Path, help="tolleranze alternative (YAML)"
    )
    sub.add_parser(
        "llm-spend",
        help="token e spesa su Claude del mese in corso, contro LLM__ANTHROPIC_BUDGET_MENSILE_USD",
    )
    sub.add_parser(
        "train",
        help="extract training samples and train the V2 ML model (LightGBM + MLflow)",
    )
    sub.add_parser(
        "fwi-rain",
        help="rifà la catena FWI con la pioggia misurata dal DPC "
        "(env: LIMEN_FWI_RAIN_FROM / _TO / _SOURCE=dpc|archivio)",
    )
    sub.add_parser(
        "radar-archive",
        help="salva il radar DPC «Merging» (CUM3 + SRT1) prima che il DPC lo perda "
        "(RADAR_ARCHIVE__CARTELLA, LIMEN_RADAR_MAX)",
    )
    sub.add_parser(
        "glofas-thresholds",
        help="soglie GloFAS v4 della piena da 2/5/20 anni per nodo, per l'etichetta "
        "della cella alluvione (#522; scarica ~500 MB una volta)",
    )
    sub.add_parser(
        "glofas-skill",
        help="skill delle ri-previsioni GloFAS 4 per anticipo e classe di fiume sulle piene "
        "note, un frammento mensile EWDS alla volta, ripresa a ogni corsa; misura soltanto "
        "(env: LIMEN_GLOFAS_SKILL_YEARS / _MONTHS / _FORM) (#808)",
    )
    sub.add_parser(
        "glofas-canary",
        help="una richiesta EWDS minima come quella della previsione GloFAS di produzione: "
        "GO se accettata e leggibile, NO-GO se la forma è cambiata "
        "(env: LIMEN_GLOFAS_CANARY_FORM) (#808)",
    )
    sub.add_parser(
        "source-canary",
        help="sonda una volta le fonti che tengono ferme delle issue (EEA, CLMS): GO se "
        "rispondono come devono (env: LIMEN_SOURCE_CANARY_SOURCE)",
    )
    sub.add_parser(
        "data-quality",
        help="job fermi o falliti e celle non misurate, in parole (#421; anche ogni notte)",
    )
    sub.add_parser(
        "verifications-report",
        help="eventi verificati contro le previsioni, per pericolo e col tasso di base "
        "(env: LIMEN_VERIFICHE_DAL / _AL)",
    )
    sub.add_parser(
        "case-report",
        help="la piena dell'Isarco del 4-5 agosto 2021 da uno snapshot congelato: copertura, "
        "massimi, figura; senza rete né database (#1075)",
    )
    sub.add_parser(
        "failure-report",
        help="perché un evento è stato mancato o un'allerta è partita senza evento, dal "
        "breakdown salvato; sola lettura (env: LIMEN_FAILURE_DAL / _AL / _RADIUS_KM) (#832)",
    )
    sub.add_parser(
        "truth-catalog",
        help="il catalogo degli eventi veri: fonti unite, doppioni, episodi, periodi (#825; "
        "env: LIMEN_TRUTH_INDEPENDENT_ONLY / _MIN_QUALITY, #874)",
    )
    sub.add_parser(
        "truth-audit",
        help="indipendenza e qualità della verità: fonti tarate, episodi indipendenti per "
        "pericolo e periodo (env: LIMEN_TRUTH_MIN_QUALITY) (#874)",
    )
    sub.add_parser(
        "gfm-coverage",
        help="quota osservabile, tempi e indipendenza di Copernicus GFM sui casi EMS, da uno "
        "snapshot; con LIMEN_GFM_SAMPLE_DIR riconta i pixel dai raster (#1071)",
    )
    sub.add_parser(
        "benchmark",
        help="champion e sfidanti: soglia scelta in calibrazione, misura in prova, intervalli "
        "per episodio (env: LIMEN_BENCHMARK_SERIE / _PERICOLO / _CHAMPION) (#826)",
    )
    sub.add_parser(
        "eo-quality-report",
        help="qualità delle evidenze satellitari del catalogo (sensore, ritardo, risoluzione, "
        "limiti noti) e recall/AUC per strato; misura soltanto (env: LIMEN_EO_QUALITY_PERICOLO "
        "/ _SERIE / _MOTORE) (#830)",
    )
    sub.add_parser(
        "susceptibility-lab",
        help="S di produzione contro frequency ratio out-of-fold, per affidabilità IFFI; "
        "sola lettura (env: LIMEN_SUSCEPTIBILITY_LAB_AOI / _SEED) (#824)",
    )
    sub.add_parser(
        "tune-alert-rule",
        help="ricerca vincolata della regola d'allerta sulle serie, solo in calibrazione "
        "(env: LIMEN_TUNE_SERIES / _HAZARD / _ENGINE / _SAMPLER / _BUDGET / _COMPARE) (#872)",
    )
    sub.add_parser(
        "prospective-shadow",
        help="prova prospettica in ombra delle proposte di regola d'allerta sul periodo "
        "sigillato, contro la regola attiva; scrive solo lab_prospective_evidence "
        "(env: LIMEN_PROSPECTIVE_HAZARD) (#876)",
    )
    sub.add_parser(
        "active-health",
        help="conferma la regola d'allerta attiva sui giorni dopo l'attivazione e la toglie "
        "se è peggiore della precedente, anche con LAB__APPLY=false "
        "(env: LIMEN_ACTIVE_HEALTH_HAZARD) (#884)",
    )
    # I controlli programmati del laboratorio (#891, #870, #876): sola lettura.
    sub.add_parser(
        "production-check",
        help="la produzione contro il cancello di #712: presi entro 72 h, carico per comune, "
        "copertura, corse cieche escluse; GO / NO-GO / inconcludente "
        "(env: LIMEN_PRODUCTION_CHECK_HAZARD / _FROM / _TO / _EXCLUDE_RUNS) (#891)",
    )
    sub.add_parser(
        "planner-report",
        help="il planner AI contro la baseline: sessioni, proposte, decisioni dell'AI, "
        "solo token (env: LIMEN_PLANNER_REPORT_DAYS) (#870)",
    )
    sub.add_parser(
        "campaign-report",
        help="le campagne a più fedeltà: budget, candidati, scelto; halving contro random "
        "allo stesso budget (#876)",
    )
    sub.add_parser(
        "shadow-report",
        help="champion vs ML-challenger comparison report (LIMEN_SHADOW_SINCE / _AOI)",
    )
    # ``limen report build`` — nested dispatcher for the static HTML risk
    # report. Only one action exists today, so this is a plain inline
    # subparser rather than a `build_subparser`-style module.
    report_parser = sub.add_parser("report", help="static HTML risk report")
    report_sub = report_parser.add_subparsers(dest="report_command", required=True)
    report_sub.add_parser("build", help="generate the report once (idempotent)")
    sub.add_parser(
        "sync-egms",
        help="refresh cell_insar_features from Copernicus EGMS (V2.1)",
    )
    sub.add_parser(
        "exposure-sync",
        help="ISPRA per-municipality exposure (residents in landslide/flood hazard areas)",
    )
    sub.add_parser(
        "geodata-sync",
        help="download every shapefile geoserver-init loads (IdroGEO, ISTAT, CORINE, geology)",
    )
    sub.add_parser(
        "load-vectors",
        help="IFFI, PAI, idraulica e comuni nello schema `sorgenti`, senza GeoServer (#426)",
    ).add_argument(
        "--force",
        dest="forza",
        action="store_true",
        help=f"ricarica anche gli shapefile non cambiati (equivale a {VETTORI_FORZA_ENV}=1)",
    )
    sub.add_parser(
        "geoserver-sync",
        help="load ISPRA IFFI + PAI from GeoServer PostGIS (GEOSERVER_SOURCE__DB_DSN)",
    ).add_argument(
        "--strict",
        dest="rigoroso",
        action="store_true",
        help=(
            "esce con 1 se una tabella IFFI, PAI o idraulica attesa manca "
            f"(equivale a {GEOSERVER_SYNC_RIGOROSO_ENV}=1, #665)"
        ),
    )
    sub.add_parser(
        "firms-sync",
        help="ingest NASA FIRMS active-fire hotspots (needs FIRMS_MAP_KEY)",
    )
    ingest_events = sub.add_parser(
        "ingest-events",
        help="dated event catalogue: ITALICA + FraneItalia (landslide), Copernicus EMS (flood)",
    )
    ingest_events.add_argument(
        "--hazard",
        choices=["landslide", "flood"],
        default="landslide",
        help=(
            "landslide: ITALICA CSV (LIMEN_ITALICA_CSV) + FraneItalia GeoPackage "
            "(LIMEN_FRANEITALIA_GPKG) + Marche-Umbria 2022 (LIMEN_MARCHE_UMBRIA_ZIP) "
            "+ RER2023 (LIMEN_RER2023_RAR); "
            "flood: Copernicus EMS perimeters"
        ),
    )
    ems_s1 = sub.add_parser(
        "ems-sentinel1",
        help=(
            "coppie Sentinel-1 / etichette Copernicus EMS per l'ML alluvione "
            "(CDSE, budget COPERNICUS__CDSE_PU_MENSILI; non entra nel punteggio)"
        ),
    )
    ems_s1.add_argument("--dry-run", action="store_true", help="piano e PU, nessuna spesa")
    ems_s1.add_argument(
        "--codes",
        dest="codici",
        default=None,
        help="attivazioni separate da virgola (default: LIMEN_EMS_S1_CODES, o tutte)",
    )
    foto = sub.add_parser(
        "satellite-images",
        help=(
            "foto Sentinel dell'area di un comune prima e dopo un evento, da guardare "
            "(CDSE, budget COPERNICUS__CDSE_PU_MENSILI; non entra nel punteggio)"
        ),
    )
    foto.add_argument("istat", help="codice ISTAT del comune, 6 cifre")
    foto.add_argument("hazard", choices=[h.value for h in HazardType])
    foto.add_argument("when", help="data e ora dell'evento con il fuso: 2026-12-25T12:00+01:00")
    sub.add_parser(
        "ems-verdicts",
        help=(
            "verdetti radar di copernicus-ems sulle mappe EMS ($DATA_ROOT/copernicus-ems/"
            "*/sentinel-1) → ems_verdetti; il backtest alluvione li riporta a parte"
        ),
    )
    dem_tiles = sub.add_parser(
        "dem-tiles",
        help="tile del rilievo (terrain-RGB in PMTiles) dal DTM, per la vista «Rilievo»",
    )
    dem_tiles.add_argument("--aoi", default=None, help="AOI regionale (default: l'Italia)")
    dem_tiles.add_argument("--zoom-max", type=int, default=11)
    export_demo = sub.add_parser(
        "export-demo",
        help="la fotografia dei dati per la demo statica: JSON, tile e manifest (sola lettura)",
    )
    export_demo.add_argument("--output", required=True, help="cartella; si scrive in DIR/data")
    export_demo.add_argument("--aoi", default=None, help="AOI separate da virgole (default: tutte)")
    export_demo.add_argument("--senza-tile", action="store_true", help="solo i JSON")
    controlli = sub.add_parser(
        "checks", help="i controlli sulle previsioni: che cosa aspettano e a che punto sono (#1048)"
    )
    controlli.add_argument("--json", action="store_true", dest="as_json")
    controlli.add_argument(
        "--changes-since",
        type=Path,
        metavar="FILE",
        help="solo ciò che è cambiato dalla lettura salvata in FILE, che poi si aggiorna",
    )
    fatto = sub.add_parser(
        "fact-check-done", help="segna finita la verifica delle notizie di oggi, anche senza eventi"
    )
    fatto.add_argument("--unattended", action="store_true", help="nessuno è intervenuto")
    fatto.add_argument("--events", type=int, required=True, help="eventi verificati")
    fatto.add_argument("--searches", type=int, required=True, help="ricerche riuscite")
    rilettura = sub.add_parser(
        "event-review", help="la rilettura delle fonti di un evento, per il collaudo"
    )
    rilettura.add_argument("slug")
    esito_rilettura = rilettura.add_mutually_exclusive_group(required=True)
    esito_rilettura.add_argument("--ok", action="store_true")
    esito_rilettura.add_argument("--wrong", action="store_true")
    rilettura.add_argument("--note", required=True)
    sub.add_parser(
        "quality-check", help="un controllo periodico (LIMEN_QUALITY_CHECK_NAME), sola lettura"
    )
    sub.add_parser(
        "forecast-acceptance",
        help="il collaudo delle previsioni di un pericolo (LIMEN_ACCEPTANCE_HAZARD), sola lettura",
    )
    cycle = sub.add_parser(
        "cycle",
        help="porta punteggi e previsione in pari, poi termina (0 se sono pronti da pubblicare)",
    )
    cycle.add_argument("--stato", action="store_true", help="solo lo stato in JSON; non calcola")
    cycle.add_argument(
        "--worker-spento", action="store_true", help="calcola qui: rifiutato se il worker è acceso"
    )
    cycle.add_argument(
        "--attesa-minuti", type=int, default=75, help="quanto aspettare il worker (default 75)"
    )
    testi = sub.add_parser(
        "region-text", help="i testi delle regioni scritti da Claude, con i numeri controllati"
    )
    azioni = testi.add_subparsers(dest="testi_azione", required=True)
    azioni.add_parser("list", help="le regioni da raccontare")
    for nome, aiuto in (
        ("context", "numeri, regole di scrittura e testo deterministico"),
        ("save", "salva il testo se supera i controlli"),
    ):
        azione = azioni.add_parser(nome, help=aiuto)
        azione.add_argument("aoi_id")
        azione.add_argument("pericolo", metavar="hazard", choices=[h.value for h in HazardType])
    azione.add_argument("--level", dest="livello", required=True, help="il livello di `context`")
    azione.add_argument("--model", dest="modello", required=True, help="chi ha scritto il testo")
    azione.add_argument("--file", type=Path, required=True, help="il testo italiano")
    azione.add_argument("--file-en", type=Path, default=None, help="la versione inglese")
    resoconto = sub.add_parser(
        "radar-event-report",
        help="il radar DPC di un evento verificato: fatti, testo, mappa e grafico orario (#643)",
    )
    resoconto.add_argument("slug", help="lo slug dell'evento in verifiche_eventi")
    registra = sub.add_parser(
        "record-verification",
        help="salva gli eventi del fact check in verifiche_eventi (e le frane nel truth set)",
    )
    registra.add_argument("files", nargs="+", help="file JSON scritti dalla skill limen-fact-check")
    registra.add_argument(
        "--new-only",
        dest="solo_nuovi",
        action="store_true",
        help="niente migrazioni, niente eventi già registrati, esito deciso dalla regola",
    )
    importa = sub.add_parser(
        "import-events",
        help="gli eventi datati di un ente (CSV o GeoJSON) nel registro delle verifiche (#509)",
    )
    importa.add_argument("file", help="CSV (virgola o punto e virgola) o GeoJSON di punti")
    importa.add_argument(
        "--authority", dest="ente", required=True, help="chi ha fornito gli eventi"
    )
    importa.add_argument(
        "--license", dest="licenza", required=True, help="la licenza dei dati, es. «CC BY 4.0»"
    )
    sub.add_parser(
        "collect-events",
        help="gli eventi della stampa: Google News, estrattore Claude, due testate (#347)",
    )
    anticipo = sub.add_parser(
        "lead-time", help="quanto prima Limen ha visto un evento (JSON su stdout, sola lettura)"
    )
    anticipo.add_argument("istat", help="codici ISTAT dei comuni, separati da virgola")
    anticipo.add_argument("pericolo", metavar="hazard", choices=[h.value for h in HazardType])
    anticipo.add_argument(
        "quando", metavar="when", help="ora dell'evento con il fuso, 2026-10-10T15:00+02:00"
    )
    anticipo.add_argument(
        "--tolerance", dest="tolleranza", type=int, default=12, help="ore attorno all'evento"
    )
    confronto = sub.add_parser(
        "bulletin-check",
        help="un evento contro Limen e il bollettino DPC del giorno prima (JSON, sola lettura)",
    )
    confronto.add_argument("istat", help="codici ISTAT dei comuni, separati da virgola")
    confronto.add_argument("pericolo", metavar="hazard", choices=[h.value for h in HazardType])
    confronto.add_argument(
        "quando", metavar="when", help="ora dell'evento con il fuso, 2026-10-10T15:00+02:00"
    )
    rapporto = sub.add_parser(
        "forecast-vs-bulletin",
        help="gli eventi veri contro Limen e il bollettino DPC del giorno prima: rapporto e "
        "CSV dei disaccordi in LIMEN_REPORTS_DIR, sola lettura (#1054)",
    )
    rapporto.add_argument(
        "--from", dest="dal", type=date.fromisoformat, help="default: la prima previsione salvata"
    )
    rapporto.add_argument(
        "--to", dest="al", type=date.fromisoformat, help="default: quattro giorni fa, al più ieri"
    )
    cause = sub.add_parser(
        "disagreements",
        help="una causa per ogni errore di Limen, con una regola semplice: rapporto e CSV in "
        "LIMEN_REPORTS_DIR, sola lettura (#1055)",
    )
    cause.add_argument(
        "--from", dest="dal", type=date.fromisoformat, help="default: la prima previsione salvata"
    )
    cause.add_argument(
        "--to", dest="al", type=date.fromisoformat, help="default: quattro giorni fa, al più ieri"
    )
    sub.add_parser(
        "ingest-fire-history",
        help=(
            "load the FIRMS country archive (MODIS 2000+, VIIRS 2012+) — no credentials "
            "(env: LIMEN_FIRE_HISTORY_FROM / _TO / _COUNTRY, LIMEN_FIRMS_CSV)"
        ),
    )
    aggiungi_parser_lab(sub)
    worker = sub.add_parser(
        "worker",
        help="processo dei batch: scheduler + IoT, senza HTTP (#77)",
    )
    worker.add_argument(
        "--health",
        action="store_true",
        help="esce 0 se il battito del worker è recente, 1 altrimenti",
    )
    sub.add_parser(
        "jobs",
        help=("cosa ha girato e quanto è durato (env: LIMEN_JOBS_JOB / _PER_AOI / _LIMIT)"),
    )
    sub.add_parser(
        "verify",
        help="fact-check archived report zones vs real landslide events (#17)",
    )
    sub.add_parser(
        "forecast-history",
        help="persist per-cell forecast trend (+24/48/72h, ≥Moderate) for the UI (#41)",
    )
    sub.add_parser(
        "mcp-serve",
        help="start the limen-ops MCP server (LIMEN_MCP_TRANSPORT=stdio|http)",
    )
    sub.add_parser(
        "ingest-kb",
        help="push the local corpus (papers + PAI + ISPRA + briefings) to the KG sidecar",
    )
    _build_sensore_subparser(sub)
    _build_misura_subparser(sub)
    _build_graph_subparser(sub)
    _build_measure_graph_subparser(sub)
    _build_misura_coltivi_subparser(sub)
    _build_analogs_subparser(sub)
    _build_ems_pai_subparser(sub)
    _build_archivia_subparser(sub)
    _build_dati_subparser(sub)
    _build_backup_subparser(sub)
    _build_static_snapshot_subparser(sub)
    return parser


def _load_dotenv() -> None:
    """Populate os.environ from .env and env/*.env for os.getenv-based knobs.

    pydantic-settings reads .env for the Settings model, but plain
    ``os.getenv`` calls (e.g. LIMEN_DEM_RASTER in the DEM/CORINE/geological
    sync jobs) do not. ``override=False`` keeps real env vars (Docker,
    shell) authoritative over the file.

    ``LIMEN_SENZA_DOTENV=1`` skips it: the lab runner (#834) strips the
    measurement knobs from its child's environment, and ``override=False``
    would put back any the file sets — a ``LIMEN_BACKTEST_CHALLENGER`` among them.
    """
    if os.getenv("LIMEN_SENZA_DOTENV") == "1":
        return
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover — python-dotenv ships with pydantic-settings
        return
    # Il primo che scrive vince: il .env, poi i file per contesto.
    load_dotenv(override=False)
    for path in reversed(ENV_FILES[:-1]):
        load_dotenv(path, override=False)


def main(argv: list[str] | None = None) -> int:
    # I vecchi nomi italiani restano alias nascosti: la coda del laboratorio,
    # i cron e gli script dei server li nominano ancora.
    argv, renamed = translate_argv(sys.argv[1:] if argv is None else argv)
    args = _build_parser().parse_args(argv)

    _load_dotenv()
    renamed_env = translate_env(os.environ)
    settings = get_settings()
    # Con stdio stdout è il protocollo MCP: una riga di log lì rompe il client.
    # Lo stesso per i comandi che su stdout scrivono un JSON.
    protocollo_su_stdout = args.command in (
        "bulletin-check",
        "checks",
        "cycle",
        "lead-time",
        "region-text",
    ) or (args.command == "mcp-serve" and trasporto_mcp() == "stdio")
    configure_logging(
        level=settings.log_level,
        json_output=settings.log_json,
        stream=sys.stderr if protocollo_su_stdout else None,
    )
    for old, new in renamed:
        log.warning("cli.deprecated_alias", old=old, new=new)
    for old, new in renamed_env:
        log.warning("cli.deprecated_alias", old=old, new=new, kind="env")

    runners: dict[str, Runner] = {
        "migrate": _run_migrate,
        "data-status": _run_data_status,
        "jobs": _run_jobs,
        "imperviousness-fetch": _run_imperviousness_fetch,
        "hrl-samples": _run_hrl_samples,
        "hrl-compare": _run_hrl_compare,
        "soil-landslides": _run_soil_landslides,
        "water-wetness-fetch": _run_water_wetness_fetch,
        "fetch-static": _run_fetch_static,
        "review-alerts": _run_review_alerts,
        "glofas-references": _run_glofas_riferimenti,
        "glofas-ewds": _run_glofas_ewds,
        "measure-river-gauges": _run_idrometri_misura,
        "faithfulness-review": _run_fedelta_racconti,
        "collect-events": _run_raccolta_eventi,
        "measure-trigger": _run_misura_innesco,
        "measure-radar": _run_misura_radar,
        "measure-radar-threshold": _run_misura_soglia_radar,
        "measure-swi": _run_misura_swi,
        "partitions": _run_partitions,
        "seed": _run_seed,
        "seed-municipalities": _run_seed_comuni,
        "bootstrap-static": _run_bootstrap_static,
        "effis-sync": _run_effis_sync,
        "ems-verdicts": _run_ems_verdetti,
        "rain-gauges-sync": _run_pluviometri_sync,
        "fire-registries": _run_catasti_incendi,
        "worldcover-sync": _run_worldcover_sync,
        "calibrate": _run_calibrate,
        "backtest": _run_backtest,
        "backtest-flood": _run_backtest_flood,
        "backtest-wildfire": _run_backtest_wildfire,
        "backtest-coseismic": _run_backtest_cosismico,
        "rain-accumulation-climatology": _run_clima_pioggia,
        "fwi-backfill": _run_fwi_backfill,
        "fwi-compare": _run_fwi_confronto,
        "fwi-climatology": _run_fwi_climatology,
        "rain-climatology": _run_rain_climatology,
        "ingv-sync": _run_ingv_sync,
        "rain-ensemble-fetch": _run_rain_ens_fetch,
        "rain-ensemble-train": _run_rain_ens_train,
        "monitor-once": _run_monitor_once,
        "forecast": _run_forecast,
        "serve": _run_server,
        "llm-check": _run_llm_check,
        "llm-spend": _run_llm_spesa,
        "train": _run_train,
        "shadow-report": _run_shadow_report,
        "verifications-report": _run_verifiche_report,
        "truth-catalog": _run_catalogo_verita,
        "truth-audit": _run_truth_audit,
        "case-report": _run_case_report,
        "failure-report": _run_failure_report,
        "gfm-coverage": _run_gfm_coverage,
        "benchmark": _run_benchmark,
        "eo-quality-report": _run_eo_quality_report,
        "susceptibility-lab": _run_susceptibility_lab,
        "tune-alert-rule": _run_tune_alert_rule,
        "prospective-shadow": _run_prospective_shadow,
        "active-health": _run_active_health,
        "production-check": _run_production_check,
        "planner-report": _run_planner_report,
        "campaign-report": _run_campaign_report,
        "weather-skill": _run_weather_skill,
        "susceptibility-validate": _run_susceptibility_validate,
        "glofas-thresholds": _run_glofas_soglie,
        "glofas-skill": _run_glofas_skill,
        "glofas-canary": _run_glofas_canary,
        "source-canary": _run_source_canary,
        "data-quality": _run_qualita_dati,
        "radar-archive": _run_radar_archivio,
        "fwi-rain": _run_fwi_pioggia,
        # only action is `build`; inspect args.report_command before adding a second.
        "report": _run_report_build,
        "sync-egms": _run_sync_egms,
        "geodata-sync": _run_geodati_sync,
        "load-vectors": _run_carica_vettori,
        "exposure-sync": _run_esposizione_sync,
        "ingest-kb": _run_ingest_kb,
        "geoserver-sync": _run_geoserver_sync,
        "firms-sync": _run_firms_sync,
        "ingest-fire-history": _run_ingest_fire_history,
        "mcp-serve": _run_mcp_serve,
        "verify": _run_verify,
        "forecast-history": _run_forecast_history,
    }
    if args.command == "region-text":
        from limen.cli import region_text

        if args.testi_azione == "list":
            return asyncio.run(region_text.elenco())
        hazard = HazardType(args.pericolo)
        if args.testi_azione == "context":
            return asyncio.run(region_text.contesto(args.aoi_id, hazard))
        return asyncio.run(
            region_text.salva(
                args.aoi_id,
                hazard,
                livello=args.livello,
                modello=args.modello,
                file=args.file,
                file_en=args.file_en,
            )
        )
    if args.command in ("checks", "fact-check-done", "event-review"):
        from limen.cli import forecast_checks

        if args.command == "checks":
            return asyncio.run(
                forecast_checks.run(as_json=args.as_json, changes_since=args.changes_since)
            )
        if args.command == "event-review":
            return asyncio.run(forecast_checks.event_review(args.slug, ok=args.ok, note=args.note))
        return asyncio.run(
            forecast_checks.fact_check_done(
                unattended=args.unattended, events=args.events, searches=args.searches
            )
        )
    if args.command == "quality-check":
        from limen.cli import quality_check

        return asyncio.run(quality_check.run())
    if args.command == "forecast-acceptance":
        from limen.cli import forecast_acceptance

        return asyncio.run(forecast_acceptance.run())
    if args.command == "cycle":
        from limen.cli.cycle import run as run_cycle

        try:
            return asyncio.run(
                run_cycle(
                    solo_stato=args.stato,
                    attesa_minuti=args.attesa_minuti,
                    worker_spento=args.worker_spento,
                )
            )
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command in ("backup", "restore"):
        try:
            return asyncio.run(_run_backup(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "static-snapshot":
        try:
            return asyncio.run(_run_static_snapshot(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "data":
        try:
            return asyncio.run(_run_dati(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "archive-report":
        return _run_archivia(args)
    if args.command == "measure":
        try:
            return asyncio.run(_run_misura(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "ems-pai-compare":
        try:
            return asyncio.run(_run_ems_pai(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "analogs":
        return asyncio.run(_run_analogs(args))
    if args.command == "build-graph":
        return asyncio.run(_run_build_graph(args))
    if args.command == "measure-graph":
        return asyncio.run(_run_measure_graph(args))
    if args.command == "measure-crop-burning":
        try:
            return asyncio.run(_run_misura_coltivi(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "sensor":
        try:
            return asyncio.run(_run_sensore(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "llm-check":
        return asyncio.run(_run_llm_check(capacita=args.capacita))
    if args.command == "weather-check":
        return asyncio.run(_run_weather_check(base_url=args.base_url))
    if args.command == "weather-profile":
        if args.action == "status":
            return _wp.status()
        return asyncio.run(_wp.check(args.base_url))
    if args.command == "weather-archive":
        return asyncio.run(
            _run_weather_archive(
                base_url=args.base_url,
                lookback_hours=args.lookback_hours,
                prune=args.prune,
                dry_run=args.dry_run,
            )
        )
    if args.command == "weather-equivalence":
        scelte = _we_options(
            os.environ,
            compare=args.compare,
            aoi=args.aoi,
            nodes=args.nodes,
            endpoint=args.endpoint,
        )
        if isinstance(scelte, str):
            sys.stderr.write(scelte + "\n")
            return 2
        codice = asyncio.run(
            _run_weather_equivalence(
                compare=scelte.compare,
                aoi=scelte.aoi,
                nodes=scelte.nodes,
                instance_url=args.instance_url,
                endpoint=scelte.endpoint,
                model=args.model,
                run_time=args.run,
                start=args.start,
                end=args.end,
                config_path=args.config,
            )
        )
        # EXIT=report solo per la corsa del laboratorio, che passa tutto
        # dall'ambiente: con `--compare` a mano i codici d'uscita restano 0/1/3.
        return codice if args.compare is not None else _we_exit(codice, os.environ)
    if args.command == "lab":
        try:
            return asyncio.run(_run_lab(args))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "worker":
        try:
            return asyncio.run(_run_worker(check_health=args.health))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "load-vectors" and args.forza:
        os.environ[VETTORI_FORZA_ENV] = "1"
    if args.command == "geoserver-sync" and args.rigoroso:
        os.environ[GEOSERVER_SYNC_RIGOROSO_ENV] = "1"
    if args.command == "bootstrap-static" and args.force:
        # Alias della variabile invece di un parametro al runner: i runner
        # hanno firma uniforme (`Runner`, nessun argomento) e leggono l'env,
        # che è la convenzione già documentata più sopra. Romperla per un
        # flag solo renderebbe questo comando l'eccezione da ricordare.
        os.environ[BOOTSTRAP_FORCE_ENV] = "1"
    if args.command == "backtest-flood" and args.hrl_input is not None:
        try:
            return asyncio.run(_run_backtest_flood(hrl_input=args.hrl_input))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "ingest-events":
        try:
            return asyncio.run(_run_ingest_events(args.hazard))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "lead-time":
        return asyncio.run(_run_anticipo(args.istat, args.pericolo, args.quando, args.tolleranza))
    if args.command == "dpc-bulletins":
        return asyncio.run(_run_dpc_bollettini(archivio=args.archivio, dal=args.dal, al=args.al))
    if args.command == "bulletin-check":
        from limen.cli import confronto_bollettino

        return asyncio.run(confronto_bollettino.run(args.istat, args.pericolo, args.quando))
    if args.command == "forecast-vs-bulletin":
        from limen.cli import forecast_vs_bulletin

        return asyncio.run(forecast_vs_bulletin.run(args.dal, args.al))
    if args.command == "disagreements":
        from limen.cli import disagreements

        return asyncio.run(disagreements.run(args.dal, args.al))
    if args.command == "ems-sentinel1":
        from limen.cli import ems_sentinel1

        codici = (
            [c.strip() for c in args.codici.split(",") if c.strip()]
            if args.codici
            else ems_sentinel1.codici_da_env()
        )
        try:
            return asyncio.run(ems_sentinel1.run(dry_run=args.dry_run, codici=codici))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "satellite-images":
        from limen.cli import satellite_images

        return asyncio.run(satellite_images.run(args.istat, args.hazard, args.when))
    if args.command == "dem-tiles":
        from limen.cli.dem_tiles import run as run_dem_tiles

        return run_dem_tiles(args.aoi, zoom_max=args.zoom_max)
    if args.command == "export-demo":
        from limen.cli.export_demo import run as run_export_demo

        aoi = [a.strip() for a in args.aoi.split(",") if a.strip()] if args.aoi else None
        try:
            return asyncio.run(
                run_export_demo(Path(args.output), aoi=aoi, senza_tile=args.senza_tile)
            )
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "import-events":
        from limen.cli.importa_eventi import run as run_importa_eventi

        try:
            return asyncio.run(run_importa_eventi(args.file, ente=args.ente, licenza=args.licenza))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "radar-event-report":
        from limen.cli.resoconto_radar import run as run_resoconto_radar

        try:
            return asyncio.run(run_resoconto_radar(args.slug))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    if args.command == "record-verification":
        try:
            return asyncio.run(_run_registra_verifica(args.files, solo_nuovi=args.solo_nuovi))
        except KeyboardInterrupt:  # pragma: no cover
            return 130
    runner = runners[args.command]
    try:
        return asyncio.run(runner())
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
