"""L'allerta per comune calcolata da limen-core, contro un Postgres vero (#884)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from limen.cli.seed import run as run_seed
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo as repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

H = HazardType.LANDSLIDE
DAY = date(2026, 12, 1)
NOW = datetime(2026, 12, 1, 20, tzinfo=UTC)
COMUNE = "999101"
VUOTO = "999102"


async def _clean(conn: Any) -> None:
    # reset_db non svuota le tabelle nuove né i comuni finti.
    await conn.execute("DELETE FROM comune_alerts WHERE istat_code IN ($1, $2)", COMUNE, VUOTO)
    await conn.execute("DELETE FROM comuni WHERE istat_code IN ($1, $2)", COMUNE, VUOTO)
    await conn.execute(
        "DELETE FROM lab_parameter_versions WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )
    await conn.execute("DELETE FROM latest_forecast WHERE hazard_type = 'landslide'")
    await conn.execute("DELETE FROM latest_risk WHERE hazard_type = 'landslide'")


async def _seed() -> tuple[str, str, str]:
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        await _clean(conn)
        celle = await conn.fetch(
            "SELECT id, ST_X(centroid) AS lon, ST_Y(centroid) AS lat FROM grid_cells"
            " WHERE aoi_id = $1 ORDER BY id",
            SEED_SMALL_AOI,
        )
        a, b, c = celle[0]["id"], celle[1]["id"], celle[-1]["id"]
        await conn.execute(
            "DELETE FROM risk_assessments WHERE cell_id = ANY($1::text[])", [a, b, c]
        )
        for istat, punto in ((COMUNE, celle[0]), (VUOTO, celle[-1])):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $1, $2,"
                " ST_Multi(ST_Expand(ST_SetSRID(ST_MakePoint($3, $4), 4326), 0.004)))",
                istat,
                SEED_SMALL_AOI,
                punto["lon"],
                punto["lat"],
            )
        await conn.execute("DELETE FROM cell_comune WHERE cell_id = ANY($1::text[])", [a, b, c])
        await conn.executemany(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)",
            [(a, COMUNE), (b, COMUNE), (c, VUOTO)],
        )
        for table in ("risk_assessments", "comune_alerts"):
            await conn.execute(
                "SELECT ensure_partitions($1, $2::date, $3::date)",
                table,
                DAY - timedelta(days=3),
                DAY + timedelta(days=4),
            )
    return a, b, c


async def _assessment(cell: str, hour: int, score: float, measured: bool | None) -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
            " computed_at, horizon, pipeline_version, measured)"
            " VALUES ($1, 'landslide', $2, 'Low', '{}'::jsonb, $3, 'now', 'v1', $4)",
            cell,
            score,
            datetime(2026, 12, 1, hour, tzinfo=UTC),
            measured,
        )


async def _row(istat: str, day: date = DAY, horizon_h: int = 0) -> Any:
    async with acquire() as conn:
        return await conn.fetchrow(
            "SELECT value, cutoff, alert, params_version_id FROM comune_alerts"
            " WHERE istat_code = $1 AND hazard_type = 'landslide' AND day = $2"
            " AND horizon_h = $3",
            istat,
            day,
            horizon_h,
        )


async def test_value_is_the_max_of_the_measured_cell_only(pg_pool: Any) -> None:
    a, b, c = await _seed()
    await _assessment(a, 9, 0.30, None)
    await _assessment(a, 10, 0.50, None)
    await _assessment(b, 10, 0.95, False)
    await _assessment(c, 10, 0.80, False)

    assert await repo.compute_and_store(H, DAY, 0, NOW) == 2

    row = await _row(COMUNE)
    assert row["value"] == pytest.approx(0.50)
    assert row["alert"] is True
    assert row["params_version_id"] is None
    # Un comune con le sole celle non misurate non è «nessun pericolo».
    vuoto = await _row(VUOTO)
    assert vuoto["value"] is None
    assert vuoto["alert"] is None


async def test_a_new_active_version_rewrites_params_version_id(pg_pool: Any) -> None:
    a, _, _ = await _seed()
    await _assessment(a, 10, 0.50, None)
    await repo.compute_and_store(H, DAY, 0, NOW)
    assert (await _row(COMUNE))["params_version_id"] is None

    async with acquire() as conn:
        version_id = await conn.fetchval(
            "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256,"
            " status) VALUES ('landslide', 'alert_rule',"
            ' \'{"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.6}\','
            " 'sha-test', 'active') RETURNING id"
        )
    await repo.compute_and_store(H, DAY, 0, NOW + timedelta(hours=1))

    row = await _row(COMUNE)
    assert row["params_version_id"] == version_id
    assert row["cutoff"] == pytest.approx(0.6)
    assert row["alert"] is False
    assert row["value"] == pytest.approx(0.50)


async def _forecast_row(cell: str, score: float, target: datetime) -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO latest_forecast (cell_id, hazard_type, horizon_h, score, class,"
            " run_at, target_at, measured) VALUES ($1, 'landslide', 24, $2, 'High', $3, $4,"
            " NULL)",
            cell,
            score,
            NOW,
            target,
        )


async def test_forecast_absent_cell_is_zero_only_for_completed_aois(pg_pool: Any) -> None:
    a, _, _ = await _seed()
    target = NOW + timedelta(hours=24)
    giorno = target.astimezone(repo.ROME).date()
    await _forecast_row(a, 0.7, target)

    # Senza regioni completate non si sa: niente riga.
    assert await repo.compute_and_store(H, giorno, 24, NOW) == 0
    assert await repo.compute_and_store(H, giorno, 24, NOW, completed_aois=[]) == 0
    assert await _row(COMUNE, giorno, 24) is None
    # Una regione che non è quella dei comuni: niente neppure per loro.
    assert await repo.compute_and_store(H, giorno, 24, NOW, completed_aois=["altra"]) == 0

    await repo.compute_and_store(H, giorno, 24, NOW, completed_aois=[SEED_SMALL_AOI])

    assert (await _row(COMUNE, giorno, 24))["value"] == pytest.approx(0.7)
    # Comune senza nessuna riga in latest_forecast, regione completata:
    # misurato e sotto Moderato, 0 e non None.
    assert (await _row(VUOTO, giorno, 24))["value"] == 0.0


async def test_forecast_row_on_the_neighbouring_day_is_never_zero_for_this_one(
    pg_pool: Any,
) -> None:
    a, _, _ = await _seed()
    # Il persist è caduto prima della mezzanotte romana: la riga High cade nel
    # giorno dopo quello che il job ha calcolato da `adesso`.
    target = datetime(2026, 12, 2, 0, 30, tzinfo=repo.ROME)
    vicino = target.astimezone(repo.ROME).date()
    chiesto = vicino - timedelta(days=1)
    await _forecast_row(a, 0.9, target)

    await repo.compute_and_store(H, chiesto, 24, NOW, completed_aois=[SEED_SMALL_AOI])

    # Il giorno è quello della riga, e lì l'allerta c'è.
    riga = await _row(COMUNE, vicino, 24)
    assert riga["value"] == pytest.approx(0.9)
    assert riga["alert"] is True
    # Per il giorno chiesto non c'è nessuno 0 né nessun `alert = false`.
    assert await _row(COMUNE, chiesto, 24) is None
    # La cella senza riga vale 0 nel giorno in cui la corsa ha previsto.
    assert (await _row(VUOTO, vicino, 24))["value"] == 0.0
