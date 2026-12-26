"""Scheduled forecast-trend persistence (issue #41).

At ``SCHEDULER__FORECAST_CELLS_HOURS_UTC`` sweep each AOI at +24/+48/+72 h and store the
≥Moderate cells in ``risk_assessments`` (horizon ``+Hh``) so the sidebar and
report can draw the past+forecast trend. Idempotent (delete-prior); no alerts,
no LLM. Best-effort: a failure is logged, never raised into the scheduler.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from limen.agents.workflows.forecast_history import FORECAST_HORIZONS, run_forecast_history
from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import comune_alerts_repo
from limen.integrations.copernicus import glofas_previsione
from limen.notifications.comune_dispatch import dispatch_comune_forecast

log = get_logger(__name__)


async def run_forecast_history_job(
    deps: AppDependencies, *, falliti: list[str] | None = None
) -> int:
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
    Chi lancia a mano li riceve in ``falliti``.
    """
    esito = await glofas_previsione.aggiorna(deps.settings)
    log.info("job.forecast_history.glofas", **esito)
    totale = 0
    for hazard in deps.settings.hazards.enabled:
        try:
            async with tracked(JOB_FORECAST_HISTORY, scope=hazard.value) as metrics:
                completed: dict[int, list[str]] = {}
                celle = await run_forecast_history(
                    settings=deps.settings, hazard=hazard, completed=completed
                )
                metrics["total"] = celle
                metrics["comune_notices"] = (
                    deps.settings.forecast.enabled and deps.settings.alert.level == "comune"
                )
                metrics["completed_aois"] = {str(h): a for h, a in completed.items()}
            totale += celle
            await _comune_alerts(deps, hazard, completed)
        except Exception as exc:
            # Scheduler job must never crash the loop — log and move on.
            log.warning(
                "job.forecast_history.failed",
                hazard=hazard.value,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            if falliti is not None:
                falliti.append(hazard.value)
    return totale


async def _comune_alerts(
    deps: AppDependencies, hazard: HazardType, completed: dict[int, list[str]]
) -> None:
    """L'allerta per comune a +24/+48/+72 h, dopo la corsa appena finita (#884).

    Dipende da `completed`: le regioni scritte dalla corsa, per orizzonte. Il
    giorno non lo sa nessuno in anticipo (`target_at` è l'ora del persist di
    ogni regione più H): lo dicono le righe, e `compute_and_store` scrive una
    riga per ogni giorno trovato. `giorno` serve solo se la corsa non ha
    lasciato righe (tutto sotto Moderato).

    Con `ALERT__LEVEL=comune` la previsione per comune parte da qui, subito
    dopo la scrittura e con lo stesso `adesso` che l'ha scritta: legge le righe
    di questa corsa su tutti i giorni, quindi non dipende da un giorno
    ricalcolato altrove né da un altro job che arrivi in tempo. Un errore nella
    spedizione si registra e non ferma né la corsa né gli altri orizzonti.
    """
    adesso = datetime.now(UTC)
    for h in FORECAST_HORIZONS:
        giorno = (adesso + timedelta(hours=h)).astimezone(comune_alerts_repo.ROME).date()
        await comune_alerts_repo.compute_and_store_safe(
            hazard, giorno, h, adesso, completed_aois=completed.get(h, [])
        )
        if deps.settings.alert.level != "comune":
            continue
        try:
            await dispatch_comune_forecast(
                deps.notification_dispatcher, deps.settings, hazard, h, adesso
            )
        except Exception as exc:
            log.error(
                "job.forecast_history.comune_dispatch_failed",
                hazard=hazard.value,
                horizon_h=h,
                error=str(exc),
                error_type=type(exc).__name__,
            )
