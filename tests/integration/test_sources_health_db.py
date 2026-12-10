"""«Salute delle sorgenti» (#842) sul PostGIS vero: stato HTTP e comuni non misurati."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from limen.data.db import acquire
from limen.data.repos import salute_repo
from limen.integrations.salute import Esito

_T = datetime(2026, 12, 7, 12, tzinfo=UTC)


async def test_the_http_status_follows_the_latest_error(reset_db: None) -> None:
    await salute_repo.riversa(
        {"openmeteo": Esito(ultimo_errore=_T - timedelta(hours=2), errore="503", stato_http=503)}
    )
    await salute_repo.riversa(
        {"openmeteo": Esito(ultimo_errore=_T, errore="Quota esaurita (429)", stato_http=429)}
    )
    # Un riversamento con un errore più vecchio non riscrive lo stato.
    await salute_repo.riversa(
        {"openmeteo": Esito(ultimo_errore=_T - timedelta(hours=5), errore="502", stato_http=502)}
    )
    # Un successo successivo lascia l'ultimo errore com'era.
    await salute_repo.riversa({"openmeteo": Esito(ultimo_ok=_T + timedelta(hours=1))})
    (riga,) = await salute_repo.fonti()
    assert riga.stato_http == 429
    assert riga.errore == "Quota esaurita (429)"
    assert riga.ultimo_ok == _T + timedelta(hours=1)


async def _seed(measured: list[bool | None]) -> None:
    async with acquire() as conn:
        # Altri test spengono dei pericoli e non li riaccendono: qui servono tutti.
        await conn.execute("UPDATE hazards SET enabled = true")
        await conn.execute(
            "INSERT INTO aoi (id, name, geom) VALUES ('it-test','Test', "
            "ST_Multi(ST_GeomFromText('POLYGON((0 0,0 2,2 2,2 0,0 0))',4326)))"
        )
        for i, m in enumerate(measured):
            cid = f"it-test|0|{i}"
            x = 0.2 + i * 0.5
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,'it-test',0,$2, ST_GeomFromText($3,4326), 1.0)",
                cid,
                i,
                f"POLYGON(({x} 0.4,{x} 0.6,{x + 0.1} 0.6,{x + 0.1} 0.4,{x} 0.4))",
            )
            await conn.execute(
                "INSERT INTO risk_assessments "
                "(cell_id, hazard_type, score, class, factors, computed_at, horizon, "
                " pipeline_version, measured) "
                "VALUES ($1,'wildfire',0,'None','{}'::jsonb, now(), 'now','v1', $2)",
                cid,
                m,
            )
        # Due comuni: il primo con due celle non misurate, il secondo con una
        # storica (NULL = misurata) e una non misurata. Un terzo senza celle.
        for code, x0 in (("C001", 0.0), ("C002", 1.0), ("C003", 5.0)):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES "
                "($1, $1, 'it-test', ST_Multi(ST_GeomFromText($2, 4326)))",
                code,
                f"POLYGON(({x0} 0,{x0} 2,{x0 + 1} 2,{x0 + 1} 0,{x0} 0))",
            )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) "
            "SELECT g.id, c.istat_code FROM grid_cells g JOIN comuni c "
            "ON ST_Contains(c.geom, g.centroid)"
        )
        await conn.execute("SELECT rebuild_latest_risk()")
        await conn.execute("SELECT refresh_mv_latest_risk()")


async def test_unmeasured_cells_and_municipalities_come_from_the_db(reset_db: None) -> None:
    await _seed([False, False, None, False])
    cells = await salute_repo.misurate()
    assert cells["wildfire"].non_misurate == 3
    assert cells["wildfire"].totali == 4
    municipalities = await salute_repo.comuni_misurati()
    # C001 non misurato, C002 misurato (basta una cella), C003 senza celle: fuori.
    assert municipalities["wildfire"].non_misurate == 1
    assert municipalities["wildfire"].totali == 2


async def test_the_history_keeps_every_flush_by_italian_day(reset_db: None) -> None:
    adesso = datetime.now(UTC)
    await salute_repo.riversa({"dpc": Esito(ultimo_ok=adesso - timedelta(minutes=5))})
    await salute_repo.riversa(
        {"dpc": Esito(ultimo_errore=adesso, errore="Quota esaurita (429)", stato_http=429)}
    )
    await salute_repo.riversa({"ingv": Esito(ultimo_ok=adesso)})
    storico = await salute_repo.storico("dpc", 7)
    assert len(storico.giorni) == 7
    assert storico.giorni[0].giorno < storico.giorni[-1].giorno
    assert sum(g.ok for g in storico.giorni) == 1
    assert sum(g.errori for g in storico.giorni) == 1
    (errore,) = storico.errori
    assert errore.stato_http == 429 and errore.dettaglio == "Quota esaurita (429)"


async def test_the_purge_drops_only_old_events(reset_db: None) -> None:
    adesso = datetime.now(UTC)
    await salute_repo.riversa({"dpc": Esito(ultimo_ok=adesso - timedelta(days=40))})
    await salute_repo.riversa({"dpc": Esito(ultimo_ok=adesso)})
    assert await salute_repo.purga_storico(30) == 1
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM source_health_events") == 1


async def test_the_lab_roles_read_the_history_but_never_write_it(reset_db: None) -> None:
    async with acquire() as conn:
        for ruolo in ("limen_lab", "limen_lab_agents"):
            assert await conn.fetchval(
                "SELECT has_table_privilege($1, 'public.source_health_events', 'SELECT')", ruolo
            )
            for priv in ("INSERT", "UPDATE", "DELETE"):
                assert not await conn.fetchval(
                    "SELECT has_table_privilege($1, 'public.source_health_events', $2)",
                    ruolo,
                    priv,
                ), (ruolo, priv)
