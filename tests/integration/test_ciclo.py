"""`limen cycle` legge lo stato dalle corse vere in `job_runs`."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from limen.api.jobs.ids import (
    JOB_FORECAST_HISTORY,
    JOB_HOURLY_MONITORING,
    JOB_WORKER_HEARTBEAT,
)
from limen.cli.cycle import leggi_stato
from limen.config.settings import get_settings
from limen.core.ciclo import carica_limiti
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import job_runs_repo

pytestmark = pytest.mark.integration


async def _corsa(job: str, scope: str | None, stato: str, **metriche: object) -> None:
    await job_runs_repo.finish(
        await job_runs_repo.start(job, scope=scope), status=stato, metrics=metriche
    )


async def test_lo_stato_viene_dalle_corse_riuscite(reset_db: None, pg_pool: object) -> None:
    base = get_settings()
    settings = base.model_copy(
        update={
            "hazards": base.hazards.model_copy(
                update={"enabled": [HazardType.LANDSLIDE, HazardType.WILDFIRE]}
            )
        }
    )
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
    completa = {str(h): ["it-prova"] for h in (24, 48, 72)}
    await _corsa(JOB_WORKER_HEARTBEAT, None, "ok")
    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "ok", hazard="landslide")
    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "error", hazard="wildfire")
    await _corsa(JOB_FORECAST_HISTORY, "landslide", "ok", completed_aois=completa)

    stato = await leggi_stato(settings, carica_limiti())

    assert stato.worker_vivo
    assert stato.punteggi_vecchi == (("it-prova", "wildfire"),)
    assert stato.previsioni_vecchie == ("wildfire",)
    assert stato.fwi_fermo_giorni is None
    assert not stato.pronto

    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "ok", hazard="wildfire")
    await _corsa(JOB_FORECAST_HISTORY, "wildfire", "ok", completed_aois=completa)

    assert (await leggi_stato(settings, carica_limiti(), datetime.now(UTC))).pronto
