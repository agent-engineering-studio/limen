"""La dedup per comune-giorno e la lettura di `comune_alerts` su Postgres vero (#884)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shapely.geometry import Polygon

from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.db import acquire
from limen.data.repos.alert_dispatches_repo import (
    AlertDispatchRow,
    comune_day_max_sent,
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
    today = rome_today()
    assert await comune_day_max_sent(["900001", "900002"], day=today) == {"900001": 0.7}
    assert await comune_day_max_sent(["900001"], day=today, hazard=HazardType.FLOOD) == {}
    assert await comune_day_max_sent(["900001"], day=today - timedelta(days=1)) == {}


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


async def test_forecast_read_takes_latest_run_not_oldest_future_day(reset_db: None) -> None:
    await _seed()
    today = rome_today()
    old_run = datetime.now(UTC) - timedelta(days=2)
    new_run = datetime.now(UTC) - timedelta(minutes=20)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', 7)")
        # Una corsa vecchia (calma) su un giorno ancora futuro; la nuova allerta su un altro.
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, computed_at) VALUES"
            " ('900001','landslide',$1,48,0.1,0.55,false,$3),"
            " ('900001','landslide',$2,48,0.9,0.55,true,$4)",
            today + timedelta(days=1),
            today + timedelta(days=2),
            old_run,
            new_run,
        )
    day, rows = await fetch_alerts(HazardType.LANDSLIDE, 48, aoi_id="cmn-test")
    assert day == today + timedelta(days=2)
    assert [(r.istat_code, r.alert) for r in rows] == [("900001", True), ("900002", None)]
    # La corsa che sta spedendo sceglie il suo giorno, e scarta le righe più vecchie di un ciclo.
    d2, fresh = await fetch_alerts(
        HazardType.LANDSLIDE,
        48,
        day=today + timedelta(days=1),
        computed_after=datetime.now(UTC) - timedelta(hours=6),
    )
    assert d2 == today + timedelta(days=1)
    # Una corsa scartata lascia i comuni non misurati, mai calmi.
    assert {(r.istat_code, r.alert, r.value) for r in fresh} == {
        ("900001", None, None),
        ("900002", None, None),
    }


async def test_comune_dispatch_counts_as_alert_sent_in_readers(reset_db: None) -> None:
    from limen.data.repos import anticipo_repo
    from limen.data.repos import failure_intelligence_repo as fi

    await _seed()
    adesso = datetime.now(UTC).replace(microsecond=0)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('risk_assessments', 3)")
    await insert_many(
        [
            AlertDispatchRow(
                cell_id=None,
                istat_code="900001",
                aoi_id="cmn-test",
                level="High",
                score=0.7,
                priority=0.7,
                channels={"capture": True},
                summary=None,
                hazard_type=HazardType.LANDSLIDE,
                dispatched_at=adesso,
            )
        ]
    )
    allerte = await fi.alerts_without_event(
        dal=adesso - timedelta(days=1), al=adesso + timedelta(hours=1)
    )
    assert [(a.istat, a.cell) for a in allerte] == [("900001", None)]
    misura = await anticipo_repo.misura(
        comuni=["900001"],
        hazard=HazardType.LANDSLIDE,
        evento_at=adesso + timedelta(hours=1),
        tolleranza_ore=12,
    )
    assert misura["allerte"] is not None
    assert misura["allerte"]["celle"] == 1


async def test_check_rejects_row_without_cell_or_comune(reset_db: None) -> None:
    import asyncpg

    await _seed()
    async with acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO alert_dispatches (aoi_id, level, score, priority, hazard_type)"
                " VALUES ('cmn-test', 'High', 0.7, 0.7, 'landslide')"
            )


async def test_comune_without_row_comes_back_unmeasured_and_run_rows_span_days(
    reset_db: None,
) -> None:
    from limen.data.repos.comune_alerts_repo import fetch_run_alerts

    await _seed()
    today = rome_today()
    run = datetime.now(UTC).replace(microsecond=0)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', 7)")
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, computed_at) VALUES"
            " ('900001','landslide',$1,48,0.7,0.55,true,$3),"
            " ('900001','landslide',$2,48,0.9,0.55,true,$3),"
            " ('900002','landslide',$2,48,0.2,0.55,false,$3)",
            today + timedelta(days=1),
            today + timedelta(days=2),
            run,
        )
    # Orizzonte 0, nessuna riga: entrambi i comuni tornano «non misurato», non spariscono.
    _, rows = await fetch_alerts(HazardType.LANDSLIDE, 0)
    assert sorted((r.istat_code, r.alert) for r in rows) == [("900001", None), ("900002", None)]
    # La corsa: un comune una volta, col valore più alto e il suo giorno; il calmo no.
    found = await fetch_run_alerts(HazardType.LANDSLIDE, 48, run)
    assert [(r.istat_code, r.value, r.day) for r in found] == [
        ("900001", 0.9, today + timedelta(days=2))
    ]
    assert await fetch_run_alerts(HazardType.LANDSLIDE, 48, run - timedelta(minutes=1)) == []


async def test_calm_row_unmeasured_now_is_served_as_unmeasured(reset_db: None) -> None:
    """C1: calmo nelle ore misurate, ma l'ultimo sweep non l'ha misurato → `alert` nullo."""
    await _seed()
    today = rome_today()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, measured_now) VALUES"
            " ('900001','landslide',$1,0,0.1,0.35,false,false),"
            " ('900002','landslide',$1,0,0.8,0.35,true,false)",
            today,
        )
    _, rows = await fetch_alerts(HazardType.LANDSLIDE, 0)
    got = {r.istat_code: (r.alert, r.measured_now) for r in rows}
    assert got == {"900001": (None, False), "900002": (True, False)}


async def test_forecast_panel_lists_comune_rows_with_name(reset_db: None) -> None:
    """I5: il pannello degli avvisi previsionali vede anche gli avvisi per comune."""
    from limen.api.endpoints.alerts import list_forecast_alerts
    from limen.data.repos.forecast_dispatches_repo import record_comune_dispatches

    await _seed()
    await record_comune_dispatches(
        [("900001", "cmn-test", rome_today() + timedelta(days=2), "High", 0.6)],
        horizon_h=48,
        channels={},
        summary="PREVISIONE",
        hazard=HazardType.LANDSLIDE,
    )
    deps: Any = object()
    body = await list_forecast_alerts(deps, since_hours=72, limit=50, hazard=None)
    assert [(i["istat_code"], i["comune"]) for i in body["items"]] == [("900001", "Uno")]


async def test_comune_max_sent_counts_only_inside_the_window(reset_db: None) -> None:
    """I4: la dedup della previsione per comune guarda dentro `FORECAST__DEDUP_WINDOW_HOURS`."""
    from limen.data.repos.forecast_dispatches_repo import (
        comune_max_sent,
        record_comune_dispatches,
    )

    await _seed()
    target = rome_today() + timedelta(days=2)
    await record_comune_dispatches(
        [("900001", "cmn-test", target, "High", 0.6)],
        horizon_h=48,
        channels={},
        summary=None,
        hazard=HazardType.LANDSLIDE,
    )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE forecast_dispatches SET dispatched_at = now() - interval '30 hours'"
            " WHERE istat_code = '900001'"
        )
    pair = [("900001", target)]
    assert await comune_max_sent(pair, horizon_h=48, window=timedelta(hours=24)) == {}
    found = await comune_max_sent(pair, horizon_h=48, window=timedelta(hours=48))
    assert found == {("900001", target): 0.6}


async def _comune_alert(conn: Any, istat: str, value: float) -> None:
    await conn.execute(
        "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
        " alert, measured_now, cells_measured) VALUES ($1, 'landslide', $2, 0, $3, 0.35,"
        " true, true, 2) ON CONFLICT (istat_code, hazard_type, day, horizon_h)"
        " DO UPDATE SET value = EXCLUDED.value",
        istat,
        rome_today(),
        value,
    )


async def test_comune_dispatch_against_the_db(reset_db: None) -> None:
    """N0/N1 su Postgres: primo invio, nessuna ripetizione, salita di classe, escalation."""
    from limen.config.settings import get_settings
    from limen.data.repos.alert_aggregates_repo import insert_aggregates
    from limen.notifications.comune_dispatch import dispatch_comune_alerts
    from limen.notifications.governance import ComuneAggregate

    await _seed()
    settings = get_settings().model_copy(deep=True)
    settings.alert.level = "comune"
    settings.notifications.telegram.subscriptions.enabled = False
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', 3)")
        await _comune_alert(conn, "900001", 0.60)

    async def send() -> int:
        return await dispatch_comune_alerts(None, settings, HazardType.LANDSLIDE)

    # Primo invio: l'aggregato con `cells_count` > 0 passa il vincolo della 039.
    assert await send() == 1
    async with acquire() as conn:
        agg = await conn.fetchrow(
            "SELECT cells_count, comune_rule FROM alert_aggregates WHERE istat_code = '900001'"
        )
    assert agg["cells_count"] == 2 and agg["comune_rule"] is True
    # Il giro dopo, stessa classe: niente.
    assert await send() == 0
    # Sale di classe (Alto → Molto alto): riparte.
    async with acquire() as conn:
        await _comune_alert(conn, "900001", 0.80)
    assert await send() == 1

    # Una cella in escalation spedita per cella nel comune 900002 non lo zittisce.
    await insert_aggregates(
        [
            ComuneAggregate(
                istat_code="900002",
                comune="Due",
                aoi_id="cmn-test",
                hazard=HazardType.LANDSLIDE,
                max_level=RiskLevel.Low,
                max_score=0.2,
                cells_count=1,
                top_cells=(("c-x", 0.2, RiskLevel.Low),),
            )
        ],
        state="sent",
    )
    async with acquire() as conn:
        await _comune_alert(conn, "900002", 0.60)
    assert await send() == 1
    async with acquire() as conn:
        n = await conn.fetchval(
            "SELECT count(*) FROM alert_dispatches WHERE istat_code IS NOT NULL"
        )
    assert n == 3


async def test_all_channels_failed_unreserves_against_the_db(reset_db: None) -> None:
    """R32 su Postgres: invio fallito ovunque, righe tolte, lo sweep dopo riparte."""
    from limen.config.settings import get_settings
    from limen.notifications.base import AlertPayload, NotificationChannel
    from limen.notifications.comune_dispatch import dispatch_comune_alerts
    from limen.notifications.dispatcher import NotificationDispatcher

    class _Channel(NotificationChannel):
        name = "probe"
        is_enabled = True

        def __init__(self, ok: bool) -> None:
            self.ok = ok

        async def send(self, payload: AlertPayload) -> bool:
            return self.ok

    await _seed()
    settings = get_settings().model_copy(deep=True)
    settings.alert.level = "comune"
    settings.notifications.telegram.subscriptions.enabled = False
    settings.notifications.rate_limit.enabled = False
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', 3)")
        await _comune_alert(conn, "900001", 0.60)

    down = NotificationDispatcher([_Channel(False)])
    assert await dispatch_comune_alerts(down, settings, HazardType.LANDSLIDE) == 0
    async with acquire() as conn:
        assert (
            await conn.fetchval("SELECT count(*) FROM alert_dispatches WHERE istat_code = '900001'")
            == 0
        )
    up = NotificationDispatcher([_Channel(True)])
    assert await dispatch_comune_alerts(up, settings, HazardType.LANDSLIDE) == 1
    assert await dispatch_comune_alerts(up, settings, HazardType.LANDSLIDE) == 0


async def test_stale_calm_row_reads_unmeasured_now(reset_db: None) -> None:
    """R32: l'ultima misura di oggi è più vecchia di `max_staleness_hours` → non misurato adesso."""
    await _seed()
    today = rome_today()
    now = datetime.now(UTC)
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', 3)")
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, measured_now, cells_measured, last_measured_at) VALUES"
            " ('900001','landslide',$1,0,0.1,0.35,false,true,2,$2),"
            " ('900002','landslide',$1,0,0.8,0.35,true,true,2,$2)",
            today,
            now - timedelta(hours=3),
        )
    _, rows = await fetch_alerts(HazardType.LANDSLIDE, 0)
    got = {r.istat_code: (r.alert, r.measured_now) for r in rows}
    # Il calmo vecchio diventa «non misurato adesso»; l'allerta vera resta vera.
    assert got == {"900001": (None, False), "900002": (True, False)}
    # Dentro la soglia la stessa riga è calma e misurata.
    _, fresh = await fetch_alerts(HazardType.LANDSLIDE, 0, max_staleness=timedelta(hours=4))
    assert {r.istat_code: r.alert for r in fresh}["900001"] is False
