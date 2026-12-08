"""Le evidenze satellitari dietro le righe del catalogo, con le sue stesse chiavi (#830)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from limen.core import catalogo_verita as cv
from limen.core import eo_quality as eoq
from limen.data.db import acquire
from limen.data.repos import catalogo_verita_repo, eo_evidence_repo

pytestmark = pytest.mark.integration

AOI = "eo-aoi"


async def _pulisci() -> None:
    async with acquire() as conn:
        await conn.execute(
            "DELETE FROM flood_events WHERE id LIKE 'EMSREO%';"
            "DELETE FROM ems_verdetti WHERE activation_code = 'EMSREO';"
            "DELETE FROM fire_perimeters WHERE id LIKE 'eo-%';"
            "DELETE FROM comuni WHERE aoi_id = 'eo-aoi';"
            "DELETE FROM aoi WHERE id = 'eo-aoi'"
        )


async def _seed() -> None:
    await _pulisci()
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'EO','region',"
            "ST_Multi(ST_MakeEnvelope(15.0, 37.0, 16.0, 38.0, 4326)))",
            AOI,
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('997001','997001',$1,"
            "ST_Multi(ST_MakeEnvelope(15.0, 37.0, 15.4, 37.2, 4326)))",
            AOI,
        )
        made_from = json.dumps(
            {
                "made_from": [
                    {
                        "sensor": "COSMO-SkyMed",
                        "sensor_type": "sar",
                        "resolution_class": "VHR2",
                        "acquisition_time": "2024-10-21T05:00:00+00:00",
                    }
                ]
            }
        )
        # Due poligoni dello stesso prodotto nello stesso comune: una sola evidenza.
        await conn.execute(
            "INSERT INTO flood_events (id, source, activation_code, event_time, observed_time,"
            " geom, attributes) VALUES"
            " ('EMSREO-aoi01-DEL0-0-0','copernicus-ems','EMSREO',$1,$2,"
            "  ST_Multi(ST_MakeEnvelope(15.05,37.05,15.06,37.06,4326)),$3::jsonb),"
            " ('EMSREO-aoi01-DEL0-1-0','copernicus-ems','EMSREO',$1,$2,"
            "  ST_Multi(ST_MakeEnvelope(15.10,37.05,15.11,37.06,4326)),$3::jsonb)",
            datetime(2024, 10, 20, 0, tzinfo=UTC),
            datetime(2024, 10, 21, 5, tzinfo=UTC),
            made_from,
        )
        await conn.execute(
            "INSERT INTO ems_verdetti (activation_code, product, aoi_label, mask_id, pair_stem,"
            " verdict, independent) VALUES"
            " ('EMSREO','AOI01_DEL_PRODUCT','AOI01','EMSREO-aoi01-DEL0','s','to check',true)"
        )
        await conn.execute(
            "INSERT INTO fire_perimeters (id, layer, fire_date, area_ha, frp_hotspots, geom)"
            " VALUES ('eo-e1','nrt.ba.poly','2024-08-02',12,3,"
            "  ST_Multi(ST_MakeEnvelope(15.25,37.05,15.27,37.07,4326)))"
        )


async def test_le_evidenze_hanno_le_chiavi_del_catalogo(reset_db: None, pg_pool: object) -> None:
    await _seed()
    try:
        lettura = await catalogo_verita_repo.leggi()
        osservazioni = await eo_evidence_repo.leggi()
    finally:
        await _pulisci()
    mie = [s for s in lettura.segnalazioni if s.regione == AOI]
    chiavi = {(s.fonte, s.chiave) for s in mie}
    assert ("ems", "EMSREO:997001") in chiavi and ("effis", "eo-e1") in chiavi
    ems = osservazioni[("ems", "EMSREO:997001")]
    assert ems.sensors == ("COSMO-SkyMed",) and ems.resolution_classes == ("VHR2",)
    assert ems.verdict == "to check" and ems.same_image_s1 is False
    q = eoq.assess(ems, eoq.eo_quality_config())
    assert q.lag_hours == 29.0 and "ems_verdict_to_check" in q.flags
    effis = osservazioni[("effis", "eo-e1")]
    assert effis.area_ha == 12 and effis.corroborations == 1
    cfg = cv.configurazione()
    ev = eoq.catalogue_evidence(mie, cfg, osservazioni, eoq.eo_quality_config())
    assert {k[1] for k in ev} == {"ems", "effis"}
