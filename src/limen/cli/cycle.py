"""``limen cycle`` — porta punteggi e previsione in pari, poi termina.

Non rifà i giri del worker: li aspetta, perché il lucchetto dello sweep vale
solo dentro il suo processo. Calcola da sé la previsione se il worker l'ha
saltata (il Mac dormiva all'ora del cron) e non la sta facendo. Calcola tutto
solo con `--worker-spento`, e solo se il worker non dà davvero segni di vita.

    limen cycle                    0 se i dati sono pronti, 1 altrimenti
    limen cycle --stato            lo stato in JSON; non scrive e non calcola
    limen cycle --attesa-minuti 75 quanto aspettare il worker
    limen cycle --worker-spento    calcola qui, senza worker, e spedisce le allerte
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import asyncpg

from limen.agents.workflows.forecast_history import FORECAST_HORIZONS
from limen.api.dependencies import AppDependencies
from limen.api.jobs.forecast_history import run_forecast_history_job
from limen.api.jobs.hourly_monitoring import run_hourly_monitoring
from limen.api.jobs.ids import (
    JOB_FORECAST_HISTORY,
    JOB_HOURLY_MONITORING,
    JOB_WORKER_HEARTBEAT,
)
from limen.cli.forecast_history import senza_spedizione
from limen.cli.fwi_backfill import backfill_tutte
from limen.config.settings import Settings, get_settings
from limen.core.ciclo import (
    CorsaPrevisione,
    LimitiCiclo,
    StatoCiclo,
    carica_limiti,
    punteggi_vecchi,
    valuta,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds
from limen.data.db import get_pool, lifespan_pool
from limen.data.repos import ciclo_repo, fwi_state_repo, job_runs_repo, map_views_repo
from limen.data.repos.aoi_repo import list_aoi_ids
from limen.data.repos.job_runs_repo import JobRun
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import RIMEDIO_INDIRIZZO, istanza_senza_indirizzo

log = get_logger(__name__)

_PASSO_S = 30.0


def _previsione(corse: Sequence[JobRun], pericolo: str) -> CorsaPrevisione | None:
    for corsa in corse:
        if corsa.scope == pericolo and corsa.status == "ok" and corsa.finished_at is not None:
            fatte = corsa.metrics.get("completed_aois") or {}
            return CorsaPrevisione(
                finita=corsa.finished_at,
                regioni={int(h): frozenset(aoi) for h, aoi in fatte.items()},
            )
    return None


async def leggi_stato(
    settings: Settings, limiti: LimitiCiclo, adesso: datetime | None = None
) -> StatoCiclo:
    adesso = adesso or datetime.now(UTC)
    regioni = await list_aoi_ids()
    pericoli = [h.value for h in settings.hazards.enabled]
    ore = math.ceil(limiti.eta_massima_punteggi_minuti / 60)
    # Una riga per regione, pericolo e giro, più i ricalcoli dopo un innesco.
    giri = await job_runs_repo.finished_since(
        JOB_HOURLY_MONITORING,
        hours=ore,
        limit=len(regioni) * len(pericoli) * (ore + 1) * 4,
        rilancia=True,
    )
    valutate: dict[tuple[str, str], datetime] = {}
    for g in giri:
        if g.status == "ok" and g.scope and g.finished_at is not None:
            valutate.setdefault((g.scope, str(g.metrics.get("hazard"))), g.finished_at)
    corse = await job_runs_repo.finished_since(
        JOB_FORECAST_HISTORY, hours=limiti.eta_massima_previsione_ore, rilancia=True
    )
    battiti = await job_runs_repo.recent(JOB_WORKER_HEARTBEAT, limit=5, rilancia=True)
    # Quote e comuni leggono tutta `latest_risk`: solo quando la risposta serve.
    vecchi = punteggi_vecchi(regioni, pericoli, valutate, adesso, limiti)
    return valuta(
        regioni=regioni,
        pericoli=pericoli,
        scadenze=FORECAST_HORIZONS,
        valutate=valutate,
        quote=None if vecchi else await ciclo_repo.quote_misurate(),
        comuni_indietro=() if vecchi else await ciclo_repo.comuni_indietro(),
        allerte=await ciclo_repo.allerte_calcolate(),
        previsioni={p: c for p in pericoli if (c := _previsione(corse, p)) is not None},
        battito=next((b.started_at for b in battiti if b.status == "ok"), None),
        fwi_ultimo=(
            await fwi_state_repo.ultimo_giorno()
            if HazardType.WILDFIRE in settings.hazards.enabled
            else None
        ),
        adesso=adesso,
        limiti=limiti,
    )


async def _previsione_in_corso(limiti: LimitiCiclo) -> bool:
    """Una corsa aperta e recente: una rimasta aperta da un riavvio non conta."""
    ultime = await job_runs_repo.recent(JOB_FORECAST_HISTORY, limit=10, rilancia=True)
    adesso = datetime.now(UTC)
    return any(
        r.status == "running"
        and (adesso - r.started_at).total_seconds() < limiti.eta_massima_punteggi_minuti * 60
        for r in ultime
    )


async def _dipendenze(settings: Settings) -> AppDependencies:
    return await AppDependencies.build(pool=get_pool(), settings=settings)


async def _meteo_raggiungibile() -> bool:
    if (nome := await istanza_senza_indirizzo()) is None:
        return True
    log.error("ciclo.meteo_senza_indirizzo", nome=nome, rimedio=RIMEDIO_INDIRIZZO)
    return False


async def _calcola_tutto(settings: Settings, stato: StatoCiclo) -> None:
    if HazardType.WILDFIRE in settings.hazards.enabled:
        soglie = load_hazard_thresholds(HazardType.WILDFIRE)
        if not isinstance(soglie, WildfireThresholds):
            raise TypeError(f"soglie incendi inattese: {type(soglie).__name__}")
        fermo = stato.fwi_fermo_giorni
        if fermo is None or fermo > soglie.fwi.max_gap_days:
            log.info("ciclo.fwi_backfill", fermo_giorni=fermo)
            await backfill_tutte(soglie)
    deps = await _dipendenze(settings)
    await run_hourly_monitoring(deps)
    await run_forecast_history_job(deps)


async def _attendi(settings: Settings, limiti: LimitiCiclo, attesa_s: float) -> StatoCiclo:
    inizio = ultimo_vivo = time.monotonic()
    previsione_tentata = False
    indietro_dal: float | None = None
    rollup_tentato = False
    while True:
        scaduto = time.monotonic() - inizio >= attesa_s
        try:
            stato = await leggi_stato(settings, limiti)
        except (OSError, TimeoutError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
            # Al risveglio il database è freddo. Non leggere non dice niente
            # del worker: il conto del battito riparte.
            log.warning("ciclo.lettura_fallita", error=str(exc), error_type=type(exc).__name__)
            if scaduto:
                raise
            ultimo_vivo = time.monotonic()
            await asyncio.sleep(_PASSO_S)
            continue
        if stato.pronto:
            return stato
        if stato.worker_vivo:
            ultimo_vivo = time.monotonic()
        elif time.monotonic() - ultimo_vivo > limiti.attesa_battito_secondi:
            log.error("ciclo.worker_fermo")
            return stato
        if not stato.comuni_indietro:
            indietro_dal = None
        elif indietro_dal is None:
            indietro_dal = time.monotonic()
        elif not rollup_tentato and time.monotonic() - indietro_dal > limiti.attesa_comuni_secondi:
            # Più di uno sweep: il refresh di fine giro non c'è stato.
            log.warning("ciclo.comuni_indietro", quanti=len(stato.comuni_indietro))
            rollup_tentato = True
            await map_views_repo.refresh_after_run()
            continue
        if (
            stato.worker_vivo
            and stato.previsioni_vecchie
            and stato.punteggi_pronti
            and not previsione_tentata
            and not await _previsione_in_corso(limiti)
        ):
            if not await _meteo_raggiungibile():
                return stato
            log.info("ciclo.previsione", pericoli=stato.previsioni_vecchie)
            previsione_tentata = True
            await run_forecast_history_job(await _dipendenze(senza_spedizione(settings)))
        elif scaduto:
            return stato
        else:
            await asyncio.sleep(_PASSO_S)


async def run(*, solo_stato: bool, attesa_minuti: int, worker_spento: bool = False) -> int:
    settings, limiti = get_settings(), carica_limiti()
    async with lifespan_pool():
        if not solo_stato and not worker_spento:
            stato = await _attendi(settings, limiti, attesa_minuti * 60)
        else:
            stato = await leggi_stato(settings, limiti)
            if worker_spento and not solo_stato and not stato.pronto:
                if stato.worker_vivo:
                    log.error("ciclo.worker_acceso")
                elif await _meteo_raggiungibile():
                    await _calcola_tutto(settings, stato)
                    stato = await leggi_stato(settings, limiti)
    await SharedHttpClient.aclose()
    sys.stdout.write(json.dumps(stato.come_json(), ensure_ascii=False) + "\n")
    return 0 if stato.pronto else 1
