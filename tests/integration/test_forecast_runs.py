"""Le corse previsionali per comune e cella sul database vero (#843)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.data.db import acquire
from limen.data.repos import forecast_runs_repo

pytestmark = pytest.mark.integration


async def test_corse_per_comune_e_cella(reset_db: None, pg_pool: object) -> None:
    adesso = datetime.now(UTC).replace(second=0, microsecond=0)
    oggi = adesso.replace(hour=0, minute=0)
    # Le corse a ogni ora piena: due fasce da un'ora, la corrente e la precedente.
    ore = list(range(24))
    corrente = adesso.replace(minute=0)
    precedente = corrente - timedelta(hours=1)
    async with acquire() as conn:
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1, $2)",
            (oggi - timedelta(days=2)).date(),
            (oggi + timedelta(days=1)).date(),
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('099001', 'p',"
            " 'it-prova', ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        for i in range(2):
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
                " ($1, 'it-prova', 0, $2, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)",
                f"c-{i}",
                i,
            )
            await conn.execute(
                "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, '099001')", f"c-{i}"
            )
        righe = [
            ("c-0", precedente + timedelta(minutes=1), "+24h", 0.5, "Moderate", True),
            ("c-0", corrente + timedelta(seconds=1), "+24h", 0.6, "High", True),
            ("c-1", corrente + timedelta(seconds=2), "+24h", 0.8, "VeryHigh", True),
            ("c-1", corrente + timedelta(seconds=2), "+48h", 0.5, "Moderate", False),
            # Un altro pericolo non entra.
            ("c-1", corrente + timedelta(seconds=3), "+72h", 0.9, "VeryHigh", True),
        ]
        for cella, quando, h, score, classe, misurata in righe:
            await conn.execute(
                "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
                " computed_at, horizon, pipeline_version, measured) VALUES ($1, $2, $3, $4,"
                " '{}'::jsonb, $5, $6, 'v1-forecast', $7)",
                cella,
                "flood" if h == "+72h" else "landslide",
                score,
                classe,
                quando,
                h,
                misurata,
            )

    fine = adesso + timedelta(minutes=1)
    comune = await forecast_runs_repo.forecast_runs(
        hazard="landslide", ore_utc=ore, minuto=0, adesso=fine, istat_code="099001"
    )
    nuova, vecchia = comune["runs"][:2]
    assert nuova["slot"] == corrente.isoformat()
    assert [p["level"] for p in nuova["steps"]] == ["VeryHigh", None, None]
    assert nuova["steps"][1]["measured"] is False and nuova["steps"][1]["stored"] is True
    assert nuova["steps"][2]["stored"] is False
    assert vecchia["steps"][0]["level"] == "Moderate"
    # Solo le fasce con righe sono corse.
    assert len(comune["runs"]) == 2

    cella = await forecast_runs_repo.forecast_runs(
        hazard="landslide", ore_utc=ore, minuto=0, adesso=fine, cell_id="c-0"
    )
    assert cella["runs"][0]["steps"][0]["level"] == "High"
