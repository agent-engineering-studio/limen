"""Il carico per orizzonte e giorno di `carico_giorni.sql` sul database vero (#978)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import carico_repo

pytestmark = pytest.mark.integration

_INSERT = (
    "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
    " computed_at, horizon, pipeline_version, measured) VALUES ($1, $2::hazard_type,"
    " 0.5, 'Moderate', '{}'::jsonb, $3, $4, 'v1-forecast', $5)"
)


async def test_per_giorno_separa_gli_orizzonti_e_toglie_la_corsa_guasta(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        oggi = await conn.fetchval("SELECT (now() AT TIME ZONE 'Europe/Rome')::date")
        tre_giorni_fa = oggi - timedelta(days=3)
        ieri, due_giorni_fa = oggi - timedelta(days=1), oggi - timedelta(days=2)
        corsa = datetime.combine(tre_giorni_fa, datetime.min.time(), UTC) + timedelta(hours=8)
        guasta = corsa + timedelta(hours=6)
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1, $2)", tre_giorni_fa, oggi
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        for i, istat in enumerate(("099001", "099002", "099003", "099004")):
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
        ids = [
            await conn.fetchval(
                "INSERT INTO job_runs (job_id, host, status, started_at, finished_at)"
                " VALUES ($1, 'test', 'ok', $2::timestamptz,"
                " $2::timestamptz + interval '10 minutes') RETURNING id",
                JOB_FORECAST_HISTORY,
                t,
            )
            for t in (corsa, guasta)
        ]
        await conn.executemany(
            _INSERT,
            [
                # La corsa buona: un comune per orizzonte.
                ("c-099001", "landslide", corsa, "+24h", True),
                ("c-099002", "landslide", corsa, "+48h", True),
                ("c-099003", "landslide", corsa, "+72h", None),
                # Lo stesso comune a +24 e +48 sullo stesso giorno conta una volta
                # nell'unione; il giorno entra a +24 h perché ha una riga sopra.
                ("c-099002", "landslide", corsa + timedelta(hours=24), "+24h", True),
                # Un altro pericolo non entra.
                ("c-099004", "flood", corsa, "+24h", True),
                # La corsa guasta: tutti sopra, a ogni orizzonte.
                *[
                    (f"c-09900{i}", "landslide", guasta, h, None)
                    for i in range(1, 5)
                    for h in ("+24h", "+48h", "+72h")
                ],
            ],
        )

    adesso = datetime.now(UTC)
    try:
        senza = await carico_repo.per_giorno(
            HazardType.LANDSLIDE, dal=None, al=adesso, escluse=[ids[1]]
        )
        assert senza.comuni == 4
        # Ieri (+48 h) e due giorni fa (+24 h) e oggi (+72 h), Europe/Rome.
        assert senza.sopra[24] == {due_giorni_fa: 1, ieri: 1}
        assert senza.sopra[48] == {ieri: 1}
        assert senza.sopra[72] == {oggi: 1}
        assert senza.sopra[0] == {due_giorni_fa: 1, ieri: 1, oggi: 1}

        con = await carico_repo.per_giorno(HazardType.LANDSLIDE, dal=None, al=adesso)
        assert con.sopra[24][due_giorni_fa] == 4
        assert con.sopra[48][ieri] == 4
        assert con.sopra[0][oggi] == 4

        # Lo stesso conto di `carico.sql`, a +24 h e nell'unione.
        lordo = (await carico_repo.misura(dal=None, al=adesso, escluse=[ids[1]]))[
            HazardType.LANDSLIDE
        ]
        assert lordo.comuni_giorno_sopra == sum(senza.sopra[0].values())
        assert lordo.comuni_giorno_sopra_24h == sum(senza.sopra[24].values())
        assert lordo.giorni == len(senza.sopra[0])
        assert lordo.giorni_24h == len(senza.sopra[24])
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM job_runs WHERE host = 'test'")
