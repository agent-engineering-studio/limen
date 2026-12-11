"""Le segnalazioni del catalogo, collocate nel comune dalla geometria (#825)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import catalogo_verita_repo

pytestmark = pytest.mark.integration

AOI = "cv-aoi"


async def _pulisci() -> None:
    # reset_db non svuota queste due tabelle: le righe del test non devono
    # restare per i test che le leggono dopo (test_franeitalia_db).
    async with acquire() as conn:
        await conn.execute(
            "DELETE FROM landslide_events WHERE id LIKE 'cv-%';"
            "DELETE FROM catasti_incendi WHERE id LIKE 'cv-%'"
        )


async def _seed() -> None:
    await _pulisci()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'CV','region',"
            "ST_Multi(ST_MakeEnvelope(15.0, 37.0, 16.0, 38.0, 4326)))",
            AOI,
        )
        for istat, x in (("998001", 15.0), ("998002", 15.2)):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1,$1,$2,"
                "ST_Multi(ST_MakeEnvelope($3, 37.0, $4, 37.2, 4326)))",
                istat,
                AOI,
                x,
                x + 0.2,
            )
        quando = datetime(2024, 10, 20, 6, tzinfo=UTC)
        # Una frana nel primo comune, una in mare: la seconda resta fuori.
        await conn.execute(
            "INSERT INTO landslide_events (id, source, event_time, temporal_accuracy,"
            " geographic_accuracy, region, geom) VALUES"
            " ('cv-1','franeitalia',$1,'T1','P1','SI',ST_SetSRID(ST_MakePoint(15.1,37.1),4326)),"
            " ('cv-2','franeitalia',$1,'T1','P1','SI',ST_SetSRID(ST_MakePoint(14.0,37.1),4326))",
            quando,
        )
        # Due poligoni della stessa attivazione nel secondo comune: una riga sola.
        await conn.execute(
            "INSERT INTO flood_events (id, source, activation_code, event_time, geom) VALUES"
            " ('cv-f1','copernicus-ems','EMSRCV',$1,"
            "  ST_Multi(ST_MakeEnvelope(15.25,37.05,15.26,37.06,4326))),"
            " ('cv-f2','copernicus-ems','EMSRCV',$1,"
            "  ST_Multi(ST_MakeEnvelope(15.30,37.05,15.31,37.06,4326)))",
            quando,
        )
        await conn.execute(
            "INSERT INTO catasti_incendi (id, fonte, fire_date, area_ha, geom) VALUES"
            " ('cv-i1','catasto_sardegna','2024-08-01',3,"
            "  ST_Multi(ST_MakeEnvelope(15.05,37.05,15.06,37.06,4326)))"
        )
        # Lo stesso incendio nei due strati EFFIS: conta solo nrt.ba.poly.
        await conn.execute(
            "INSERT INTO fire_perimeters (id, layer, fire_date, area_ha, geom) VALUES"
            " ('cv-e1','nrt.ba.poly','2024-08-02',40,"
            "  ST_Multi(ST_MakeEnvelope(15.25,37.05,15.27,37.07,4326))),"
            " ('cv-e1','ms:modis.ba.poly','2024-08-03',35,"
            "  ST_Multi(ST_MakeEnvelope(15.25,37.05,15.27,37.07,4326)))"
        )
        await conn.execute(
            "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at, precisione_ora,"
            " luogo, comuni, misura) VALUES"
            " ('cv-alluvione','flood','mancata',$1,'T2','CV','{998001,998002}','{}'),"
            " ('cv-frana','landslide','mancata',$1,'T2','CV','{998001}','{}')",
            quando,
        )


async def test_ogni_fonte_diventa_una_riga_per_comune(reset_db: None, pg_pool: object) -> None:
    await _seed()
    try:
        lettura = await catalogo_verita_repo.leggi()
    finally:
        await _pulisci()
    mie = [s for s in lettura.segnalazioni if s.regione == AOI]
    per_fonte = sorted((s.hazard.value, s.fonte, s.istat) for s in mie)
    assert per_fonte == [
        ("flood", "cronaca", "998001"),
        ("flood", "cronaca", "998002"),
        ("flood", "ems", "998002"),
        ("landslide", "franeitalia", "998001"),
        ("wildfire", "catasti", "998001"),
        ("wildfire", "effis", "998002"),
    ]
    # Le frane della cronaca si leggono da landslide_events, non due volte.
    assert not [s for s in mie if s.hazard is HazardType.LANDSLIDE and s.fonte == "cronaca"]
    incendio = next(s for s in mie if s.fonte == "catasti")
    assert incendio.quando == datetime(2024, 8, 1, 12, tzinfo=UTC)
    effis = next(s for s in mie if s.fonte == "effis")
    assert effis.quando == datetime(2024, 8, 2, 12, tzinfo=UTC)
    assert lettura.fuori_dai_comuni.get("landslide:franeitalia", 0) >= 1


async def test_la_cronaca_porta_testate_distinte_ed_ente(reset_db: None, pg_pool: object) -> None:
    """#874: le testate distinte di una verifica e la presenza di un ente, per la qualità."""
    await _seed()
    try:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at,"
                " precisione_ora, luogo, comuni, fonti, misura) VALUES"
                " ('cv-incendio','wildfire','mancata',$1,'T1','CV','{998001}',"
                "  $2::jsonb,'{}')",
                datetime(2024, 8, 10, 15, tzinfo=UTC),
                '[{"testata": "La Nuova"}, {"testata": "la nuova"},'
                ' {"testata": "ANSA"}, {"ente": "Regione", "licenza": "CC BY 4.0"}]',
            )
        lettura = await catalogo_verita_repo.leggi()
    finally:
        await _pulisci()
    mie = {(s.hazard.value, s.fonte, s.istat): s for s in lettura.segnalazioni if s.regione == AOI}
    incendio = mie[("wildfire", "cronaca", "998001")]
    assert (incendio.outlets, incendio.authority) == (3, True)
    alluvione = mie[("flood", "cronaca", "998001")]
    assert (alluvione.outlets, alluvione.authority) == (1, False)
    frana = mie[("landslide", "franeitalia", "998001")]
    assert (frana.outlets, frana.authority) == (1, False)


async def _correggi(hazard: str, event_id: str, field: str, old: str, new: str) -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO event_corrections (hazard_type, event_id, field, old_value, new_value,"
            " reason, actor) VALUES ($1::hazard_type, $2, $3, $4::jsonb, $5::jsonb, 'prova',"
            " 'cli:prova')",
            hazard,
            event_id,
            field,
            old,
            new,
        )


async def test_le_date_corrette_spostano_i_poligoni_di_alluvione_e_catasti(
    reset_db: None, pg_pool: object
) -> None:
    """#884: una data corretta sposta i poligoni EMS dell'evento e il catasto; EFFIS no."""
    from limen.cli.backtest_wildfire import Verita, sql_incendi

    await _seed()
    try:
        assert (await catalogo_verita_repo.polygon_overlay(HazardType.FLOOD)).times == {}
        await _correggi(
            "flood",
            "ems:EMSRCV:998002",
            "occurred_at",
            '"2024-10-20T06:00:00+00:00"',
            '"2024-10-18T06:00:00+00:00"',
        )
        await _correggi(
            "wildfire",
            "catasti:cv-i1",
            "occurred_at",
            '"2024-08-01T12:00:00+00:00"',
            '"2024-07-30T00:00:00+02:00"',
        )
        await _correggi(
            "wildfire",
            "effis:cv-e1",
            "occurred_at",
            '"2024-08-02T12:00:00+00:00"',
            '"2024-07-29T12:00:00+00:00"',
        )
        flood = await catalogo_verita_repo.polygon_overlay(HazardType.FLOOD)
        fire = await catalogo_verita_repo.polygon_overlay(HazardType.WILDFIRE)
        sql, extra = catalogo_verita_repo.overlaid_floods(
            "SELECT e.id, e.event_time FROM flood_events e WHERE e.id LIKE 'cv-%' ORDER BY 1",
            flood,
            1,
        )
        incendi, extra_i = sql_incendi(Verita(fonte="tutte"), fire, 1)
        async with acquire() as conn:
            allagate = await conn.fetch(sql, *extra)
            bruciate = await conn.fetch(f"SELECT fire_date FROM ({incendi}) p ORDER BY 1", *extra_i)
    finally:
        await _pulisci()
    nuova = datetime(2024, 10, 18, 6, tzinfo=UTC)
    assert flood.times == {"cv-f1": nuova, "cv-f2": nuova}
    assert [(r["id"], r["event_time"]) for r in allagate] == [("cv-f1", nuova), ("cv-f2", nuova)]
    assert fire.times == {"cv-i1": datetime(2024, 7, 29, 22, tzinfo=UTC)}
    # Il catasto prende il giorno corretto (civile, non quello di UTC); il
    # perimetro di v_fire_perimeters (l'altro strato EFFIS) resta quello della fonte.
    assert [r["fire_date"].isoformat() for r in bruciate] == ["2024-07-30", "2024-08-03"]


async def test_una_verifica_doppione_di_un_evento_ems_si_fonde(
    reset_db: None, pg_pool: object
) -> None:
    """#884: il doppione verso un altro registro si risolve leggendo il catalogo."""
    from limen.data.repos import verifiche_eventi_repo

    await _seed()
    try:
        await _correggi(
            "flood", "cronaca:cv-alluvione:998002", "duplicate_of", "null", '"ems:EMSRCV:998002"'
        )
        await _correggi("flood", "cronaca:cv-alluvione:998001", "duplicate_of", "null", '"ems:no"')
        righe = [r for r in await verifiche_eventi_repo.elenca() if r.slug.startswith("cv-")]
        corrections = await verifiche_eventi_repo.load_corrections()
        external = await verifiche_eventi_repo.external_targets(righe, corrections)
        overlays = await verifiche_eventi_repo.overlays_for(righe, corrections)
    finally:
        await _pulisci()
    # Solo la destinazione che c'è; la segnalazione nel secondo comune esce, la
    # verifica resta nel primo.
    assert external == {HazardType.FLOOD: frozenset({"ems:EMSRCV:998002"})}
    assert overlays["cv-alluvione"].comuni == ("998001",)
    assert not overlays["cv-alluvione"].merged
