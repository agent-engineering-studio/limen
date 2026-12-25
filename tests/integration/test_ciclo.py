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
from limen.data.repos import job_runs_repo, map_views_repo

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
        # Altri test ne spengono qualcuno, e la tabella non si azzera.
        await conn.execute("UPDATE hazards SET enabled = true")
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
    completa = {str(h): ["it-prova"] for h in (24, 48, 72)}
    await _corsa(JOB_WORKER_HEARTBEAT, None, "ok")
    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "ok", hazard="landslide")
    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "error", hazard="wildfire")
    await _corsa(JOB_FORECAST_HISTORY, "landslide", "ok", completed_aois=completa)

    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, area_km2, geom)"
            " SELECT 'c' || i, 'it-prova', 0, i, 1,"
            " ST_MakeEnvelope(15 + i * 0.01, 41, 15.01 + i * 0.01, 41.01, 4326)"
            " FROM generate_series(1, 4) i"
        )
        # Una cella su quattro non misurata; NULL vale misurata.
        await conn.execute(
            "INSERT INTO latest_risk (cell_id, hazard_type, computed_at, score, class, measured)"
            " SELECT 'c' || i, p::hazard_type, now(), 0.1, 'None', CASE WHEN i = 1 THEN false END"
            " FROM generate_series(1, 4) i, unnest(ARRAY['landslide', 'wildfire']) p"
        )

    stato = await leggi_stato(settings, carica_limiti())

    assert stato.worker_vivo
    assert stato.punteggi_vecchi == (("it-prova", "wildfire"),)
    assert stato.previsioni_vecchie == ("landslide", "wildfire")
    assert stato.fwi_fermo_giorni is None
    assert stato.allerte_vecchie == ("landslide", "wildfire")
    assert not stato.pronto

    await _corsa(JOB_HOURLY_MONITORING, "it-prova", "ok", hazard="wildfire")
    await _corsa(JOB_FORECAST_HISTORY, "wildfire", "ok", completed_aois=completa)

    freschi = await leggi_stato(settings, carica_limiti())
    assert freschi.punteggi_vecchi == ()
    assert freschi.non_misurati == (("it-prova", "landslide"), ("it-prova", "wildfire"))

    async with acquire() as conn:
        await conn.execute("UPDATE latest_risk SET measured = true")
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('072006', 'c', 'it-prova',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code)"
            " SELECT 'c' || i, '072006' FROM generate_series(1, 4) i"
        )
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, cutoff)"
            " SELECT '072006', p::hazard_type, CURRENT_DATE, h, 0.5"
            " FROM unnest(ARRAY[0, 24, 48, 72]) h, unnest(ARRAY['landslide', 'wildfire']) p"
        )

    senza_rollup = await leggi_stato(settings, carica_limiti())
    assert senza_rollup.comuni_indietro == (("it-prova", "landslide"), ("it-prova", "wildfire"))
    assert not senza_rollup.pronto

    await map_views_repo.refresh_after_run()

    assert (await leggi_stato(settings, carica_limiti(), datetime.now(UTC))).pronto
