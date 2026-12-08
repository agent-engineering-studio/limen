"""`comuni_dispatched_within` e la lettura di `comune_alerts` su Postgres vero (#884)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from shapely.geometry import Polygon

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos.alert_dispatches_repo import (
    AlertDispatchRow,
    comuni_dispatched_within,
    insert_many,
)
from limen.data.repos.aoi_repo import upsert_aoi
from limen.data.repos.comune_alerts_repo import fetch_alerts, rome_today

pytestmark = pytest.mark.integration

_AOI = Polygon([(16.86, 41.12), (16.88, 41.12), (16.88, 41.14), (16.86, 41.14), (16.86, 41.12)])


async def _seed() -> None:
    await upsert_aoi(id="cmn-test", name="cmn", kind="test", geom=_AOI)
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES "
            "('900001', 'Uno', 'cmn-test', ST_Multi(ST_GeomFromText("
            "'POLYGON((16.86 41.12,16.88 41.12,16.88 41.14,16.86 41.14,16.86 41.12))', 4326))), "
            "('900002', 'Due', 'cmn-test', ST_Multi(ST_GeomFromText("
            "'POLYGON((16.86 41.12,16.88 41.12,16.88 41.14,16.86 41.14,16.86 41.12))', 4326)))"
        )


async def test_dedup_per_comune_and_hazard(reset_db: None) -> None:
    await _seed()
    await insert_many(
        [
            AlertDispatchRow(
                cell_id=None,
                istat_code="900001",
                aoi_id="cmn-test",
                level="High",
                score=0.7,
                priority=0.7,
                channels={},
                summary=None,
                hazard_type=HazardType.LANDSLIDE,
            )
        ]
    )
    w = timedelta(hours=3)
    assert await comuni_dispatched_within(["900001", "900002"], window=w) == {"900001"}
    assert await comuni_dispatched_within(["900001"], window=w, hazard=HazardType.FLOOD) == set()
    later = datetime.now(UTC) + timedelta(hours=4)
    assert await comuni_dispatched_within(["900001"], window=w, now=later) == set()


async def test_fetch_reads_only_today_and_keeps_none(reset_db: None) -> None:
    await _seed()
    today = rome_today()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert) VALUES ('900001','landslide',$1,0,0.8,0.55,true),"
            " ('900002','landslide',$1,0,NULL,0.55,NULL),"
            " ('900001','landslide',$2,0,0.9,0.55,true)",
            today,
            today - timedelta(days=1),
        )
    day, rows = await fetch_alerts(HazardType.LANDSLIDE, 0)
    assert day == today
    assert [(r.istat_code, r.alert) for r in rows] == [("900001", True), ("900002", None)]
    _, only = await fetch_alerts(HazardType.LANDSLIDE, 0, only_alerting=True)
    assert [r.istat_code for r in only] == ["900001"]
    assert (await fetch_alerts(HazardType.LANDSLIDE, 48))[0] is None
