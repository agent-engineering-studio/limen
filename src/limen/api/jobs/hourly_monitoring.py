"""Hourly job — run the MAF workflow for every active AOI."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_HOURLY_MONITORING, JOB_NIGHTLY
from limen.config.settings import BackupSettings, RadarArchiveSettings
from limen.core.logging import get_logger
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo, map_views_repo
from limen.notifications.comune_dispatch import dispatch_comune_alerts

log = get_logger(__name__)

# Lo sweep nazionale può durare più del tick orario: un secondo run
# concorrente raddoppia il carico sul DB e affama le regioni in coda.
# Il tick che trova il lock occupato salta (il prossimo riparte comunque
# stale-first, quindi nessuna regione resta indietro).
_sweep_lock = asyncio.Lock()
#: Il calcolo di `comune_alerts` (orizzonte 0) e la spedizione per comune, in
#: fila fra lo sweep orario e le corse del radar e di FIRMS: la dedup legge,
#: spedisce e scrive, e l'upsert vince l'ultimo. In-process perché il worker
#: gira a una replica (niente lock distribuito).
comune_lock = asyncio.Lock()

#: Le 48 ore che lo step meteo delle frane legge, più il blocco CUM3 a cavallo.
_GIORNI_MERGING_ORARIO = 3
#: Il tetto dell'aggiornamento orario: sta davanti allo sweep di ogni
#: pericolo, e un DPC appeso non deve portarsi via il tick (#78).
_ATTESA_MERGING_ORARIO_S = 180.0


#: Quanto indietro si guarda in `job_runs` per ordinare lo sweep. Una regione
#: o un pericolo che non ha una corsa riuscita da più di così va in testa,
#: come uno mai valutato.
_ORDINE_FINESTRA = timedelta(days=7)


async def _aois_stale_first(hazard: HazardType = DEFAULT_HAZARD) -> list[str]:
    """AOIs ordered by oldest assessment first (never-assessed in testa).

    Lo sweep nazionale dura più del tick orario: con l'ordine alfabetico
    fisso le regioni in coda (Toscana, Veneto, …) non venivano MAI
    valutate — ogni tick ripartiva dalla testa.

    L'ultima valutazione si legge dalle corse riuscite in `job_runs` (una riga
    per regione e pericolo, con `metrics.hazard`), non da `latest_risk`: sono
    1,3 GB quasi tutti JSON, e a cache fredda il loro MAX ci metteva 31 s,
    oltre i 30 del pool — lo sweep intero falliva prima di cominciare
    (13/11/2026). Su `job_runs` sono ~40 ms.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT a.id
            FROM aoi a
            LEFT JOIN (
                SELECT scope AS aoi_id, MAX(finished_at) AS ts
                FROM job_runs
                WHERE job_id = $2
                  AND status = 'ok'
                  AND started_at > now() - $3::interval
                  AND metrics->>'hazard' = $1
                GROUP BY scope
            ) m ON m.aoi_id = a.id
            ORDER BY m.ts ASC NULLS FIRST, a.id
            """,
            hazard.value,
            JOB_HOURLY_MONITORING,
            _ORDINE_FINESTRA,
        )
    return [str(r["id"]) for r in rows]


async def _hazards_stale_first(enabled: Sequence[HazardType]) -> list[HazardType]:
    """Hazards ordered by oldest assessment first.

    The AOI loop is stale-first for a reason: the national sweep outlives the
    tick, so a fixed order starves whatever comes last. With the hazard loop
    outermost, a fixed hazard order brings the same starvation back one level
    up — every restart would resume from the first hazard. Ordering both axes
    by staleness closes it.
    """
    if len(enabled) < 2:
        return list(enabled)
    # Da `job_runs`, come `_aois_stale_first` e per la stessa ragione.
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT metrics->>'hazard' AS hazard_type, MAX(finished_at) AS ts
            FROM job_runs
            WHERE job_id = $2
              AND status = 'ok'
              AND started_at > now() - $3::interval
              AND metrics->>'hazard' = ANY($1::text[])
            GROUP BY 1
            """,
            [h.value for h in enabled],
            JOB_HOURLY_MONITORING,
            _ORDINE_FINESTRA,
        )
    seen = {HazardType(r["hazard_type"]): r["ts"] for r in rows}
    # Never assessed sorts first; ties keep the configured order.
    return sorted(enabled, key=lambda h: (seen.get(h) is not None, seen.get(h)))


def sweep_metrics(result: Any, *, cells: int) -> dict[str, Any]:
    """Metriche di un AOI, dai record che il workflow già produce.

    Pubblica perché ha tre chiamanti (#78): oltre allo sweep orario, i due
    trigger event-driven — nowcast radar e FIRMS — che dopo la #78 girano con
    lo stesso profilo e hanno bisogno delle stesse metriche perché il briefing
    asincrono possa trovarli.

    Il runtime misura ogni nodo in `NodeExecutionRecord.duration_seconds`
    (`workflow_runtime/builder.py`), quindi i tempi per passo sono già lì: la
    issue proponeva un dizionario `timings` sul contesto, ma sarebbe stato un
    secondo posto dove misurare la stessa cosa, e i due sarebbero divergiti al
    primo nodo aggiunto.

    I nomi dei nodi diventano chiavi `<nodo>_s` in minuscolo: `RiskScoring`
    → `riskscoring_s`. Leggibile e stabile — un nodo rinominato cambia la
    chiave, che è corretto: è un passo diverso.
    """
    ctx = result.context
    assessment = ctx.assessment
    out: dict[str, Any] = {
        "cells": cells,
        "assessment_id": ctx.assessment_id,
        # I due campi vivono su `AggregateAssessment`, non sul contesto, e si
        # chiamano `analysis` e `briefing_it`. Al primo giro li leggevo dal
        # contesto e la metrica diceva `llm_called=False` mentre 140 s su 156
        # erano andati all'LLM: una metrica che mente è peggio di nessuna.
        "llm_called": bool(
            assessment is not None and (assessment.analysis is not None or assessment.briefing_it)
        ),
    }
    if assessment is not None:
        out["high_or_above"] = assessment.cells_high_or_above
        # La distribuzione serve al briefing asincrono (#78): decide con la
        # stessa regola che il nodo LLM applicava dentro lo sweep
        # (`briefing_min_level`), e senza i conteggi dovrebbe rileggersi le
        # righe di ogni regione per scoprire che non c'è niente da raccontare.
        out["cells_by_level"] = dict(assessment.cells_by_level)
    # Il modello meteo che ha risposto davvero, il primario e i saltati
    # (#859): `/api/provenienza` lo legge da qui, l'ultima corsa per regione.
    meteo = ctx.notes.get("meteo")
    if isinstance(meteo, dict):
        out["meteo"] = meteo
    for node in result.nodes:
        out[f"{node.name.lower()}_s"] = round(node.duration_seconds, 3)
    return out


async def _score_one_aoi(
    *,
    deps: AppDependencies,
    workflow: Any,
    hazard: HazardType,
    aoi_id: str,
    limit: asyncio.Semaphore,
) -> tuple[str, int]:
    """Valuta una regione, sotto semaforo. Ritorna ``(aoi_id, celle)``.

    Funzione di modulo e non chiusura dentro il ciclo: una chiusura
    catturerebbe `hazard` e `workflow` per riferimento, e oggi è innocuo solo
    perché il `gather` è atteso dentro la stessa iterazione. Diventerebbe un
    bug il giorno che qualcuno sposta l'attesa fuori — che è esattamente il
    genere di modifica che questo passo invita a fare.
    """
    async with limit:
        ctx = MonitoringContext(
            aoi_id=aoi_id,
            hazard_type=hazard,
            valuation_time=datetime.now(UTC),
            enable_insitu=deps.settings.enable_insitu,
        )
        # Una riga per regione: una sola riga per sweep direbbe che è durato
        # N, venti dicono quale regione lo fa durare — che è l'informazione
        # che serve prima di ottimizzare (#74).
        async with tracked(JOB_HOURLY_MONITORING, scope=aoi_id) as metrics:
            metrics["hazard"] = hazard.value
            try:
                result = await workflow.run(ctx)
            except Exception as exc:  # never bring the scheduler down
                log.error(
                    "job.hourly_monitoring.error",
                    aoi_id=aoi_id,
                    hazard=hazard.value,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
                metrics["status"] = "error"
                metrics["error_type"] = type(exc).__name__
                return aoi_id, 0
            cells = len(result.context.cell_results)
            metrics.update(sweep_metrics(result, cells=cells))
            log.info(
                "job.hourly_monitoring.aoi.done",
                aoi_id=aoi_id,
                hazard=hazard.value,
                cells=cells,
                assessment_id=result.context.assessment_id,
            )
            return aoi_id, cells


async def avvisa_backup_vecchio(cfg: BackupSettings) -> None:
    """Il backup notturno (#304) che non riesce da più di
    ``BACKUP__ETA_MASSIMA_ORE``: lo dice l'orario, perché il notturno fermo non
    può dirlo da sé. Spento il backup, tace: lo dice già il notturno."""
    from limen.data.repos import job_runs_repo

    if not cfg.attivo:
        return
    ultimo = await job_runs_repo.ultimo_riuscito(JOB_NIGHTLY, scope="backup")
    if ultimo is None or datetime.now(UTC) - ultimo > timedelta(hours=cfg.eta_massima_ore):
        log.warning(
            "integration.degraded",
            label="backup.stale",
            ultimo_ok=None if ultimo is None else ultimo.isoformat(),
            eta_massima_ore=cfg.eta_massima_ore,
        )


async def aggiorna_merging(cfg: RadarArchiveSettings) -> None:
    """Le ultime ore del «Merging» nell'archivio, prima che le frane le leggano (#360).

    Il passo notturno arriva fino alla sera prima: senza questo, le ore che
    contano di più — quelle appena cadute — resterebbero del modello. Un
    download fallito lascia quelle ore al modello, non ferma lo sweep.
    """
    from limen.integrations.dpc.merging_archive import archivia

    try:
        await asyncio.wait_for(
            archivia(
                Path(cfg.cartella),
                giorni=_GIORNI_MERGING_ORARIO,
                massimo=cfg.file_per_notte,
                recenti_prima=True,
            ),
            timeout=_ATTESA_MERGING_ORARIO_S,
        )
    except Exception as exc:
        log.warning(
            "integration.degraded",
            source="dpc_merging_archive",
            error=str(exc),
            error_type=type(exc).__name__,
        )


async def run_hourly_monitoring(deps: AppDependencies) -> dict[str, int]:
    """Run the workflow over every AOI; return per-AOI cell counts."""
    await avvisa_backup_vecchio(deps.settings.backup)
    if _sweep_lock.locked():
        log.info("job.hourly_monitoring.skip", reason="previous sweep still running")
        # Il salto si registra, e non come errore: è voluto. Non registrarlo
        # nasconderebbe che il sistema è in ritardo su se stesso, che è
        # esattamente il sintomo per cui questa tabella esiste (#75).
        async with tracked(JOB_HOURLY_MONITORING) as metrics:
            metrics["status"] = "skipped"
            metrics["reason"] = "previous sweep still running"
        return {}
    async with _sweep_lock:
        return await _run_sweep(deps)


async def _comune_alerts(hazard: HazardType, inizio: datetime, adesso: datetime) -> None:
    """L'allerta per comune dopo che le celle sono scritte (#884).

    Il giorno in corso, e il giorno italiano in cui lo sweep è partito se è
    un altro: l'ultimo sweep prima di mezzanotte finisce dopo, e le sue celle
    appartengono al giorno prima. Non ferma lo sweep: se fallisce, si registra.
    """
    rome = comune_alerts_repo.ROME
    for giorno in sorted({inizio.astimezone(rome).date(), adesso.astimezone(rome).date()}):
        await comune_alerts_repo.compute_and_store_safe(hazard, giorno, 0, adesso)


async def dispatch_comune_safe(deps: AppDependencies, hazard: HazardType) -> None:
    """Con ``ALERT__LEVEL=comune``, spedisce i comuni in allerta adesso; mai un'eccezione.

    Va chiamata dopo ``comune_alerts`` della corsa: il comune che la supera
    adesso parte adesso. La dedup per comune-giorno assorbe le ripetizioni.
    """
    if deps.settings.alert.level != "comune":
        return
    try:
        await dispatch_comune_alerts(deps.notification_dispatcher, deps.settings, hazard)
    except Exception as exc:
        log.error(
            "job.hourly_monitoring.comune_dispatch_failed",
            hazard=hazard.value,
            error=str(exc),
            error_type=type(exc).__name__,
        )


async def comune_alerts_after_trigger(
    deps: AppDependencies, hazard: HazardType, start: datetime
) -> None:
    """Dopo una corsa fuori orario (radar, FIRMS): il rollup per comune, sempre,
    e le allerte con ``ALERT__LEVEL=comune``.

    Il workflow non spedisce più per soglia a quel livello: senza questo, una
    regione svegliata dal radar aspetterebbe lo sweep orario per l'allerta.
    """
    if deps.settings.alert.level == "comune":
        async with comune_lock:
            await _comune_alerts(hazard, start, datetime.now(UTC))
            await dispatch_comune_safe(deps, hazard)
    # Dopo l'allerta, che non legge il rollup e non deve aspettarlo.
    await map_views_repo.refresh_after_run()


async def _run_sweep(deps: AppDependencies) -> dict[str, int]:
    """Sweep every enabled hazard over every AOI.

    Keyed by AOI with the cell count summed across hazards, so with a single
    hazard enabled the numbers are exactly what this job has always returned.
    The per-hazard detail is in the log line, and lands in ``job_runs`` when
    #75 ships.
    """
    out: dict[str, int] = {}
    inizio = datetime.now(UTC)
    hazards = await _hazards_stale_first(deps.settings.hazards.enabled)
    if not hazards:
        log.warning("job.hourly_monitoring.no_hazards")
        return out
    if HazardType.LANDSLIDE in hazards and deps.settings.radar_archive.per_frane:
        await aggiorna_merging(deps.settings.radar_archive)

    for hazard in hazards:
        # Stale-first *per hazard*: each one has its own last-assessed time,
        # so ordering by a mixed timestamp would starve whichever hazard
        # happens to lag.
        aois = await _aois_stale_first(hazard)
        if not aois:
            log.info("job.hourly_monitoring.no_aois", hazard=hazard.value)
            continue
        try:
            # Profilo orario: niente LLM, niente shadow (#78).
            workflow = deps.build_workflow(hazard=hazard, profile="hourly")
        except Exception as exc:
            # A hazard that cannot be scored (no engine, no thresholds) must
            # not take the other hazards down with it.
            log.error(
                "job.hourly_monitoring.workflow_unavailable",
                hazard=hazard.value,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            continue
        # Regioni in parallelo, con un semaforo (#77). Il limite non è la CPU
        # — la macchina ne ha 64 e lo scoring vero è lo 0,6% del tempo — ma il
        # rate limit di Open-Meteo e la contesa sul database. Con l'LLM che
        # domina i 156 s di una regione, poche regioni concorrenti bastano a
        # riempire l'attesa.
        #
        # **Niente ProcessPoolExecutor** per lo scoring, che la issue
        # proponeva: misurato al passo 1, `RiskScoring` costa 0,86 s su 10.353
        # celle contro 155,7 s di sweep. Spostarlo fra processi significherebbe
        # serializzare bundle Pydantic avanti e indietro per contendersi meno
        # dell'1% del tempo — quasi certamente più costo che guadagno, e
        # complessità certa.
        limit = asyncio.Semaphore(deps.settings.scheduler.sweep_concurrency)
        # `return_exceptions=True`: una regione che esplode fuori dal try —
        # per esempio annullata — non deve portarsi via le altre diciannove.
        results = await asyncio.gather(
            *(
                _score_one_aoi(
                    deps=deps,
                    workflow=workflow,
                    hazard=hazard,
                    aoi_id=aoi_id,
                    limit=limit,
                )
                for aoi_id in aois
            ),
            return_exceptions=True,
        )
        for item in results:
            if isinstance(item, BaseException):
                log.error("job.hourly_monitoring.task_failed", error=str(item))
                continue
            aoi_id, cells = item
            out[aoi_id] = out.get(aoi_id, 0) + cells
        async with comune_lock:
            await _comune_alerts(hazard, inizio, datetime.now(UTC))
            await dispatch_comune_safe(deps, hazard)
    await map_views_repo.refresh_after_run()
    log.info(
        "job.hourly_monitoring.done",
        hazards=[h.value for h in hazards],
        aois=len(out),
        per_aoi=out,
    )
    return out
