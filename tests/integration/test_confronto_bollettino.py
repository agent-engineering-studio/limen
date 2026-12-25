"""La previsione del giorno prima, letta da ``comune_alerts`` (#1054)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from limen.cli.seed import run as run_seed
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def test_si_legge_solo_la_riga_a_24_ore_di_quel_giorno(reset_db: None) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    calcolata = datetime(2026, 12, 25, 17, tzinfo=UTC)
    try:
        async with acquire() as conn:
            await conn.executemany(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $1, $2,"
                " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
                [("999201", SEED_SMALL_AOI), ("999202", SEED_SMALL_AOI)],
            )
            await conn.executemany(
                "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value,"
                " cutoff, alert, computed_at)"
                " VALUES ('999201', 'landslide', $1, $2, $3::float8, 0.35, $3::float8 >= 0.35, $4)",
                [
                    (date(2026, 12, 26), 24, 0.5, calcolata),
                    (date(2026, 12, 26), 0, 0.1, calcolata),
                    (date(2026, 12, 26), 48, 0.2, calcolata),
                    (date(2026, 12, 27), 24, 0.3, calcolata),
                ],
            )
        con, senza = await comune_alerts_repo.previsione_del_giorno_prima(
            HazardType.LANDSLIDE, date(2026, 12, 26), ["999201", "999202"]
        )
        assert (con.valore, con.avviso, con.calcolata) == (0.5, True, calcolata)
        assert (senza.istat, senza.avviso, senza.calcolata) == ("999202", None, None)
        assert senza.lon == pytest.approx(15.05)
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM comune_alerts WHERE istat_code LIKE '9992%'")
            await conn.execute("DELETE FROM comuni WHERE istat_code LIKE '9992%'")
