"""Scheduled forecast-trend persistence (issue #41).

At ``SCHEDULER__FORECAST_CELLS_HOURS_UTC`` sweep each AOI at +24/+48/+72 h and store the
≥Moderate cells in ``risk_assessments`` (horizon ``+Hh``) so the sidebar and
report can draw the past+forecast trend. Idempotent (delete-prior); no alerts,
no LLM. Best-effort: a failure is logged, never raised into the scheduler.
"""

from __future__ import annotations

from limen.agents.workflows.forecast_history import run_forecast_history
from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.core.logging import get_logger
from limen.integrations.copernicus import glofas_previsione

log = get_logger(__name__)


async def run_forecast_history_job(deps: AppDependencies) -> int:
    """La previsione per cella, per **ogni** pericolo abilitato.

    Girava solo per il pericolo di default, cioè le frane: la colonna dei
    comuni mostrava il futuro di un pericolo su tre, e una cella con
    l'incendio alto non aveva nessuna previsione d'incendio — senza che niente
    lo dicesse, se non una riga in piccolo nella testata. Il workflow
    previsionale sapeva già fare gli altri due: l'alluvione con i suoi trigger
    per nodo, l'incendio camminando la catena FWI fino al giorno previsto
    senza scriverlo (`FwiUpdateExecutor`).

    Un pericolo che fallisce non ferma gli altri: la previsione delle frane
    non deve saltare perché GloFAS ha risposto 429.

    Prima dei pericoli, la previsione GloFAS dall'EWDS (se c'è la chiave):
    l'alluvione di questo giro la legge già dalla tabella. Il passo non alza.

    Ogni pericolo ha la sua riga in `job_runs` (`scope` = pericolo): la riga
    della corsa resta `ok` anche se un pericolo fallisce, e il carico di
    `carico.sql` deve sapere quali pericoli hanno girato davvero (#345).
    """
    esito = await glofas_previsione.aggiorna(deps.settings)
    log.info("job.forecast_history.glofas", **esito)
    totale = 0
    for hazard in deps.settings.hazards.enabled:
        try:
            async with tracked(JOB_FORECAST_HISTORY, scope=hazard.value) as metrics:
                celle = await run_forecast_history(settings=deps.settings, hazard=hazard)
                metrics["total"] = celle
            totale += celle
        except Exception as exc:
            # Scheduler job must never crash the loop — log and move on.
            log.warning(
                "job.forecast_history.failed",
                hazard=hazard.value,
                error=str(exc),
                error_type=type(exc).__name__,
            )
    return totale
