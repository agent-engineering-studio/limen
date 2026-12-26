"""Le corse previsionali per comune e cella sul database vero (#843)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.api.jobs.ids import JOB_FORECAST_HISTORY
from limen.data.db import acquire
from limen.data.repos import forecast_runs_repo

pytestmark = pytest.mark.integration


async def test_corse_per_comune_e_cella(reset_db: None, pg_pool: object) -> None:
    # A metà dell'ora precedente: `fine` (un minuto dopo) resta nella stessa
    # fascia anche se il test parte alle 23:59 (fallito così il 7/12/2026).
    adesso = datetime.now(UTC).replace(minute=30, second=0, microsecond=0) - timedelta(hours=1)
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
        # Il registro dello scheduler, una riga per pericolo. La corsa
        # precedente non ce l'ha: le sue righe bastano a dire che è girata.
        registro = [
            ("landslide", corrente, "ok"),
            # Riuscita senza nessuna cella da Moderato in su (frana v1.1).
            ("landslide", corrente - timedelta(hours=2), "ok"),
            ("landslide", corrente - timedelta(hours=3), "error"),
            # Un altro pericolo non dice nulla della frana.
            ("wildfire", corrente - timedelta(hours=4), "ok"),
        ]
        for pericolo, partita, esito in registro:
            await conn.execute(
                "INSERT INTO job_runs (job_id, scope, host, status, started_at, finished_at)"
                " VALUES ($1, $2, 'test', $3, $4::timestamptz,"
                " $4::timestamptz + interval '5 minutes')",
                JOB_FORECAST_HISTORY,
                pericolo,
                esito,
                partita + timedelta(seconds=30),
            )

    fine = adesso + timedelta(minutes=1)
    comune = await forecast_runs_repo.forecast_runs(
        hazard="landslide", ore_utc=ore, minuto=0, adesso=fine, istat_code="099001"
    )
    per_fascia = {r["slot"]: r for r in comune["runs"]}
    nuova = per_fascia[corrente.isoformat()]
    vecchia = per_fascia[precedente.isoformat()]
    assert nuova["state"] == "rows"
    # L'emissione è la partenza registrata dallo scheduler.
    assert nuova["issued_at"] == (corrente + timedelta(seconds=30)).isoformat()
    assert [p["level"] for p in nuova["steps"]] == ["VeryHigh", None, None]
    assert nuova["steps"][1]["measured"] is False and nuova["steps"][1]["stored"] is True
    assert nuova["steps"][2]["stored"] is False
    assert vecchia["state"] == "rows"
    assert vecchia["steps"][0]["level"] == "Moderate"
    vuota = per_fascia[(corrente - timedelta(hours=2)).isoformat()]
    assert vuota["state"] == "empty"
    assert [p["stored"] for p in vuota["steps"]] == [False, False, False]
    assert per_fascia[(corrente - timedelta(hours=3)).isoformat()]["state"] == "failed"
    assert per_fascia[(corrente - timedelta(hours=4)).isoformat()]["state"] == "missing"
    # Tutte le fasce cercate hanno uno stato, dalla più recente.
    assert len(comune["runs"]) == 8
    assert comune["runs"][0]["slot"] == corrente.isoformat()

    cella = await forecast_runs_repo.forecast_runs(
        hazard="landslide", ore_utc=ore, minuto=0, adesso=fine, cell_id="c-0"
    )
    assert cella["runs"][0]["steps"][0]["level"] == "High"


async def test_la_testata_sa_della_corsa_senza_righe(reset_db: None, pg_pool: object) -> None:
    """Una corsa riuscita a zero celle è una corsa: lo dice il registro."""
    from limen.api.jobs.ids import JOB_FORECAST_MONITORING
    from limen.data.repos.forecast_schedule import forecast_schedule

    partita = datetime.now(UTC) - timedelta(hours=1)
    async with acquire() as conn:
        # reset_db non svuota job_runs: le corse del test prima sarebbero le più recenti.
        await conn.execute("DELETE FROM job_runs WHERE job_id = $1", JOB_FORECAST_HISTORY)
        for pericolo, esito, celle in (("landslide", "ok", 0), ("wildfire", "error", None)):
            await conn.execute(
                "INSERT INTO job_runs (job_id, scope, host, status, started_at, finished_at,"
                " metrics) VALUES ($1, $2, 'test', $3, $4::timestamptz,"
                " $4::timestamptz + interval '5 minutes',"
                " jsonb_strip_nulls(jsonb_build_object('total', $5::int)))",
                JOB_FORECAST_HISTORY,
                pericolo,
                esito,
                partita,
                celle,
            )
    stato = await forecast_schedule(
        JOB_FORECAST_MONITORING,
        interval_hours=6,
        horizon_hours=72,
        cells_job_id=JOB_FORECAST_HISTORY,
        abilitati=["landslide", "wildfire"],
        alert_level="comune",
    )
    corse = stato["cells"]["runs_by_hazard"]
    assert corse["landslide"]["state"] == "empty"
    assert corse["wildfire"]["state"] == "failed"
    assert "flood" not in corse
    # Nessuna delle due ha registrato regioni misurate: «zero celle» non è calma.
    assert stato["cells"]["gaps"] == ["landslide", "wildfire"]
    # E nessuna dice di aver spedito gli avvisi.
    assert stato["notices_checked"] is False
    # La frana ha una corsa anche senza righe in `latest_forecast`.
    assert "landslide" in stato["cells"]["last_run_by_hazard"]
