"""La misura di `anticipo.sql` gira sul database vero (#347)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import anticipo_repo

pytestmark = pytest.mark.integration


async def test_la_misura_dice_da_quando_ci_sono_le_partizioni(
    reset_db: None, pg_pool: object
) -> None:
    async def partizioni_dal() -> date:
        misura = await anticipo_repo.misura(
            comuni=["000000"],
            hazard=HazardType.LANDSLIDE,
            evento_at=datetime.now(UTC) - timedelta(hours=1),
            tolleranza_ore=12,
        )
        assert misura["celle"] == 0
        return date.fromisoformat(misura["partizioni_dal"])

    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('risk_assessments', 3)")
        oggi = await conn.fetchval("SELECT (now() AT TIME ZONE 'UTC')::date")
    # Partizioni create in anticipo e vuote non sono storico (13/11/2026: dal
    # 4/11 contro righe dal 6/11): senza righe vale «da oggi».
    assert await partizioni_dal() == oggi

    ieri = oggi - timedelta(days=1)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('risk_assessments', $1, $2)", ieri, oggi)
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-p', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
            " ('c-p', 'it-p', 0, 0, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)"
        )
        await conn.execute(
            "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
            " computed_at, horizon, pipeline_version) VALUES ('c-p', 'landslide', 0.1,"
            " 'Low', '{}'::jsonb, $1, '24h', 'v1')",
            datetime.combine(ieri, datetime.min.time(), UTC) + timedelta(hours=12),
        )
        await conn.execute("ANALYZE risk_assessments")
    assert await partizioni_dal() == ieri


async def test_il_pericolo_e_valutato_se_ha_girato_la_regione_dell_evento(
    reset_db: None, pg_pool: object
) -> None:
    from limen.api.jobs.ids import JOB_HOURLY_MONITORING

    evento = datetime.now(UTC) - timedelta(hours=2)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('risk_assessments', 3)")
        for aoi in ("it-prova", "it-altra"):
            await conn.execute(
                "INSERT INTO aoi (id, name, kind, geom) VALUES ($1, $1, 'region',"
                " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
                aoi,
            )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('099001', 'Prova',"
            " 'it-prova', ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
            " ('c-prova', 'it-prova', 0, 0, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)"
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ('c-prova', '099001')"
        )

    async def valutato() -> tuple[bool, bool]:
        m = await anticipo_repo.misura(
            comuni=["099001"], hazard=HazardType.LANDSLIDE, evento_at=evento, tolleranza_ore=12
        )
        return bool(m["pericolo_valutato"]), bool(m["fondo_valutato"])

    async def corsa(scope: str, stato: str, prima: timedelta = timedelta(hours=5)) -> None:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO job_runs (job_id, scope, host, status, started_at, metrics)"
                " VALUES ($1, $2, 'test', $3, $4, '{\"hazard\": \"landslide\"}')",
                JOB_HOURLY_MONITORING,
                scope,
                stato,
                evento - prima,
            )

    assert await valutato() == (False, False)
    # Un'altra regione che gira non copre questa; una corsa fallita neppure.
    await corsa("it-altra", "ok")
    await corsa("it-prova", "error")
    assert await valutato() == (False, False)
    # La sua regione è girata, anche se lo sweep calmo non ha scritto righe.
    await corsa("it-prova", "ok")
    try:
        # Girata nelle ore prima ma non nei giorni del fondo: un pericolo
        # appena acceso non ha fondo, e non lo si legge come fondo basso.
        assert await valutato() == (True, False)
        await corsa("it-prova", "ok", prima=timedelta(days=6))
        assert await valutato() == (True, True)
    finally:
        # `job_runs` non è fra le tabelle di `reset_db`.
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")


async def test_la_previsione_e_valutata_se_una_corsa_riuscita_puntava_all_evento(
    reset_db: None, pg_pool: object
) -> None:
    from limen.api.jobs.ids import JOB_FORECAST_HISTORY

    evento = datetime.now(UTC) - timedelta(hours=2)

    async def valutata() -> bool:
        m = await anticipo_repo.misura(
            comuni=["000000"], hazard=HazardType.LANDSLIDE, evento_at=evento, tolleranza_ore=12
        )
        return bool(m["previsione_valutata"])

    async def corsa(prima: timedelta, stato: str = "ok", scope: str | None = None) -> None:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO job_runs (job_id, scope, host, status, started_at, finished_at)"
                " VALUES ($1, $2, 'test', $3, $4::timestamptz,"
                " $4::timestamptz + interval '1 hour')",
                JOB_FORECAST_HISTORY,
                scope,
                stato,
                evento - prima,
            )

    try:
        assert not await valutata()
        # Fallita, o partita sei giorni prima: non puntava all'evento.
        await corsa(timedelta(hours=48), "error")
        await corsa(timedelta(days=6))
        assert not await valutata()
        # Partita 48 h prima, ma con le frane fallite dentro una corsa
        # riuscita: per le frane non ha guardato niente (#345).
        await corsa(timedelta(hours=48))
        await corsa(timedelta(hours=48) - timedelta(minutes=5), "error", "landslide")
        assert not await valutata()
        # Una corsa dello storico, senza righe per pericolo: vale per tutti.
        await corsa(timedelta(hours=60))
        assert await valutata()
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")


async def test_una_previsione_senza_pioggia_non_e_una_previsione(
    reset_db: None, pg_pool: object
) -> None:
    """#345: la sola riga non misurata non coglie l'evento, e non lo fa mancare."""
    from limen.api.jobs.ids import JOB_FORECAST_HISTORY

    evento = datetime.now(UTC) - timedelta(hours=2)
    partenza = evento - timedelta(hours=48)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('risk_assessments', 3)")
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1::date, $2::date)",
            partenza.date(),
            evento.date(),
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('099001', 'Prova',"
            " 'it-prova', ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
            " ('c-prova', 'it-prova', 0, 0, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)"
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ('c-prova', '099001')"
        )
        await conn.execute(
            "INSERT INTO job_runs (job_id, scope, host, status, started_at)"
            " VALUES ($1, NULL, 'test', 'ok', $2)",
            JOB_FORECAST_HISTORY,
            partenza,
        )

    async def riga(misurata: bool) -> None:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
                " computed_at, horizon, pipeline_version, measured) VALUES ('c-prova',"
                " 'landslide', 0.45, 'Moderate', '{}'::jsonb, $1, '+48h', 'v1-forecast', $2)",
                partenza,
                misurata,
            )

    async def misura() -> dict[str, object]:
        return await anticipo_repo.misura(
            comuni=["099001"], hazard=HazardType.LANDSLIDE, evento_at=evento, tolleranza_ore=12
        )

    try:
        await riga(False)
        m = await misura()
        assert m["classe_prevista_max"] is None
        assert m["previsione_valutata"] is False
        await riga(True)
        m = await misura()
        assert m["classe_prevista_max"] == "Moderate"
        assert m["previsione_valutata"] is True
        # La stessa corsa esclusa (#978, la corsa guasta della verifica di
        # produzione): né le sue righe né la corsa contano più.
        async with acquire() as conn:
            corsa = await conn.fetchval("SELECT id FROM job_runs WHERE host = 'test'")
        m = await anticipo_repo.misura(
            comuni=["099001"],
            hazard=HazardType.LANDSLIDE,
            evento_at=evento,
            tolleranza_ore=12,
            escluse=[corsa],
        )
        assert m["classe_prevista_max"] is None
        assert m["previsione_valutata"] is False
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")
