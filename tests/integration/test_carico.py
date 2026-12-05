"""Il carico di `carico.sql` gira sul database vero (#345)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import carico_repo

pytestmark = pytest.mark.integration


async def test_il_carico_conta_i_comuni_giorno_sopra_soglia_sui_giorni_valutati(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        oggi = await conn.fetchval("SELECT (now() AT TIME ZONE 'Europe/Rome')::date")
        ieri, l_altro_ieri = oggi - timedelta(days=1), oggi - timedelta(days=2)
        corsa = datetime.combine(l_altro_ieri, datetime.min.time(), UTC) + timedelta(hours=12)
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1, $2)", l_altro_ieri, oggi
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        for i, istat in enumerate(("099001", "099002")):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $1, 'it-prova',"
                " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
                istat,
            )
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
                " ($1, 'it-prova', 0, $2, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)",
                f"c-{istat}",
                i,
            )
            await conn.execute(
                "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)",
                f"c-{istat}",
                istat,
            )

    async def frana() -> carico_repo.Carico | None:
        return (await carico_repo.misura(dal=None, al=None)).get(HazardType.LANDSLIDE)

    async def registra(stato: str) -> None:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO job_runs (job_id, host, status, started_at)"
                " VALUES ($1, 'test', $2, $3)",
                JOB_FORECAST_HISTORY,
                stato,
                corsa,
            )

    try:
        # Nessuna corsa, o una fallita: niente giorni valutati, quindi nessun
        # carico — non un carico zero.
        assert await frana() is None
        await registra("error")
        assert await frana() is None

        # Una corsa riuscita l'altro ieri guarda ieri, oggi e domani; domani
        # è futuro e resta fuori. Nessuna riga = tutti sotto Moderato.
        await registra("ok")
        calmo = await frana()
        assert calmo is not None
        assert (calmo.giorni, calmo.comuni, calmo.comuni_giorno_sopra) == (2, 2, 0)
        assert (calmo.dal_giorno, calmo.al_giorno) == (ieri, oggi)
        assert calmo.quota == 0.0

        # Ieri visto solo senza pioggia (#345): il Moderato è la sola S, e il
        # giorno esce dal conto invece di passare per calmo.
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
                " computed_at, horizon, pipeline_version, measured) VALUES ('c-099002',"
                " 'landslide', 0.45, 'Moderate', '{}'::jsonb, $1, '+24h', 'v1-forecast', false)",
                corsa,
            )
        cieco = await frana()
        assert cieco is not None
        assert (cieco.giorni, cieco.comuni_giorno_sopra) == (1, 0)
        assert (cieco.giorni_24h, cieco.quota_24h) == (0, None)
        # E accanto al bollettino quel giorno non è verde: è non valutato.
        adesso = datetime.now(UTC)
        assert await carico_repo.classi_previste(ieri, adesso, [HazardType.LANDSLIDE]) is None

        # Un comune su due previsto Moderato per ieri: 1 comune-giorno su 4.
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
                " computed_at, horizon, pipeline_version) VALUES ('c-099001', 'landslide',"
                " 0.5, 'Moderate', '{}'::jsonb, $1, '+24h', 'v1-forecast+24h')",
                corsa,
            )
        carico = await frana()
        assert carico is not None
        assert carico.comuni_giorno_sopra == 1
        assert carico.quota == pytest.approx(0.25)
        # A +24 h le corse hanno guardato solo ieri: 1 comune-giorno su 2.
        assert carico.giorni_24h == 1
        assert carico.quota_24h == pytest.approx(0.5)

        # L'altro comune Moderato per oggi solo a +48 h: entra nel lordo, non
        # nel carico a +24 h. Una riga senza pioggia (`measured` falso) è la
        # sola predisposizione statica e non conta in nessuno dei due (#345).
        async with acquire() as conn:
            await conn.executemany(
                "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
                " computed_at, horizon, pipeline_version, measured) VALUES ($1, 'landslide',"
                " 0.5, 'Moderate', '{}'::jsonb, $2, $3, 'v1-forecast', $4)",
                [
                    ("c-099002", corsa, "+48h", True),
                    ("c-099002", corsa + timedelta(hours=24), "+24h", False),
                ],
            )
        carico = await frana()
        assert carico is not None
        assert (carico.comuni_giorno_sopra, carico.comuni_giorno_sopra_24h) == (2, 1)
        classi = await carico_repo.classi_previste(ieri, adesso, [HazardType.LANDSLIDE])
        assert classi == {"c-099001": {HazardType.LANDSLIDE: ["Moderate"]}}

        # La finestra taglia: da oggi in poi, ieri non conta più; resta il +48 h.
        da_oggi = await carico_repo.misura(
            dal=datetime.combine(oggi, datetime.min.time(), UTC), al=None
        )
        assert da_oggi[HazardType.LANDSLIDE].giorni == 1
        assert da_oggi[HazardType.LANDSLIDE].comuni_giorno_sopra == 1
        assert da_oggi[HazardType.LANDSLIDE].quota_24h is None
    finally:
        # `job_runs` non è fra le tabelle di `reset_db`.
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")


async def test_il_carico_conta_solo_i_pericoli_riusciti_nel_giorno_di_roma(
    reset_db: None, pg_pool: object
) -> None:
    """La corsa resta `ok` anche se un pericolo fallisce: contava i giorni del
    pericolo fallito come valutati e calmi. E il giorno è quello civile
    italiano, come nel backtest per comune (#345)."""
    async with acquire() as conn:
        oggi = await conn.fetchval("SELECT (now() AT TIME ZONE 'Europe/Rome')::date")
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('099001', 'c',"
            " 'it-prova', ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
            " ('c-099001', 'it-prova', 0, 0, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)"
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ('c-099001', '099001')"
        )

    # Le 23:30 UTC sono già il giorno dopo a Roma: +24 h e +48 h puntano a
    # ieri e oggi italiani (in UTC sarebbero stati l'altro ieri e ieri, più
    # oggi a +72 h), e +72 h è domani, fuori.
    corsa = datetime.combine(oggi - timedelta(days=3), datetime.min.time(), UTC) + timedelta(
        hours=23, minutes=30
    )
    righe = [
        (None, "ok", corsa, corsa + timedelta(hours=2)),
        ("landslide", "ok", corsa + timedelta(minutes=5), corsa + timedelta(minutes=50)),
        ("flood", "error", corsa + timedelta(minutes=51), corsa + timedelta(minutes=52)),
    ]

    try:
        async with acquire() as conn:
            await conn.executemany(
                "INSERT INTO job_runs (job_id, scope, host, status, started_at, finished_at)"
                " VALUES ($1, $2, 'test', $3, $4, $5)",
                [(JOB_FORECAST_HISTORY, *r) for r in righe],
            )
        carico = await carico_repo.misura(dal=None, al=None)

        frana = carico[HazardType.LANDSLIDE]
        assert (frana.dal_giorno, frana.al_giorno, frana.giorni) == (
            oggi - timedelta(days=1),
            oggi,
            2,
        )
        assert (frana.giorni_24h, frana.comuni_giorno_sopra) == (1, 0)
        # L'alluvione è fallita e l'incendio non ha girato: nessun giorno
        # valutato, quindi nessun carico — non un carico zero.
        assert HazardType.FLOOD not in carico
        assert HazardType.WILDFIRE not in carico
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")
