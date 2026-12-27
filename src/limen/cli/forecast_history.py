"""``limen forecast-history`` — la previsione per cella, a mano (issue #41).

Lo stesso job del worker: +24/+48/+72 h per ogni regione, le celle da Moderato
in su in ``risk_assessments`` e l'allerta per comune in ``comune_alerts``.
Idempotente (cancella la corsa prima). Non spedisce notifiche.
"""

from __future__ import annotations

import os

from limen.api.dependencies import AppDependencies
from limen.api.jobs.forecast_history import run_forecast_history_job
from limen.config.settings import Settings, get_settings
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import get_pool, lifespan_pool
from limen.data.migrate import run_migrations
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import RIMEDIO_INDIRIZZO, istanza_senza_indirizzo

log = get_logger(__name__)


def senza_spedizione(settings: Settings) -> Settings:
    """Le allerte per comune si scrivono, ma le spedisce solo il worker.

    La deduplica regge le ripetizioni in fila, non due processi insieme.
    """
    return settings.model_copy(
        update={"alert": settings.alert.model_copy(update={"level": "cell"})}
    )


async def run() -> int:
    """Tutti i pericoli abilitati, come il job del worker.

    `LIMEN_FORECAST_HAZARD` la limita a uno — serve a rilanciare a mano il
    solo pericolo che una notte è fallito, senza rifare gli altri.
    """
    settings = senza_spedizione(get_settings())
    falliti: list[str] = []
    if scelto := os.getenv("LIMEN_FORECAST_HAZARD"):
        settings = settings.model_copy(
            update={
                "hazards": settings.hazards.model_copy(update={"enabled": [HazardType(scelto)]})
            }
        )
    if (nome := await istanza_senza_indirizzo()) is not None:
        log.error(
            "cli.forecast_history.meteo_senza_indirizzo", nome=nome, rimedio=RIMEDIO_INDIRIZZO
        )
        return 1
    async with lifespan_pool():
        await run_migrations()
        deps = await AppDependencies.build(pool=get_pool(), settings=settings)
        total = await run_forecast_history_job(deps, falliti=falliti)
    await SharedHttpClient.aclose()
    log.info("cli.forecast_history.done", cells=total, falliti=falliti)
    return 1 if falliti else 0


def main() -> int:
    import asyncio

    return asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
