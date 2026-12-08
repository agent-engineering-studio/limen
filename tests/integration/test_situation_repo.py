"""La situazione di un comune (#768) contro un Postgres vero: i repo che la compongono."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from limen.config.settings import Settings
from limen.core.models.hazard import HazardType
from limen.core.situation import load_situation
from limen.data.db import acquire
from limen.data.repos import comune_risk, verifiche_eventi_repo
from limen.data.repos.verifiche_eventi_repo import VerificaEvento, upsert

pytestmark = pytest.mark.integration

ISTAT = "999101"
SCHEMA = Path(__file__).parents[2] / "docs" / "contracts" / "situation-1.0.schema.json"


async def _seed() -> None:
    async with acquire() as conn:
        # reset_db non svuota latest_forecast: le righe del test prima restano.
        await conn.execute("DELETE FROM latest_forecast WHERE cell_id LIKE 'it-sit|%'")
        await conn.execute(
            "INSERT INTO aoi (id, name, geom) VALUES ('it-sit','Sit', "
            "ST_Multi(ST_GeomFromText('POLYGON((0 0,0 2,2 2,2 0,0 0))',4326)))"
        )
        for i, (x, cls, score) in enumerate([(0.5, "Moderate", 0.44), (1.5, "Low", 0.2)]):
            cid = f"it-sit|0|{i}"
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,'it-sit',0,$2, ST_GeomFromText($3,4326), 1.0)",
                cid,
                i,
                f"POLYGON(({x} 0.4,{x} 0.6,{x + 0.1} 0.6,{x + 0.1} 0.4,{x} 0.4))",
            )
            await conn.execute(
                "INSERT INTO risk_assessments "
                "(cell_id, hazard_type, score, class, factors, computed_at, horizon, "
                " pipeline_version) "
                "VALUES ($1,'landslide',$2,$3,'{}'::jsonb, now(), 'now','v1')",
                cid,
                score,
                cls,
            )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES "
            "($1,'Situville','it-sit', "
            "ST_Multi(ST_GeomFromText('POLYGON((0 0,0 2,2 2,2 0,0 0))',4326)))",
            ISTAT,
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) "
            "SELECT g.id, c.istat_code FROM grid_cells g JOIN comuni c "
            "ON ST_Contains(c.geom, g.centroid)"
        )
        await conn.execute(
            """
            INSERT INTO latest_forecast
                (cell_id, hazard_type, horizon_h, score, class, run_at, target_at, measured)
            VALUES ('it-sit|0|0', 'landslide', 48, 0.61, 'High', now() - interval '1 hour',
                    now() + interval '47 hours', true),
                   ('it-sit|0|1', 'landslide', 24, 0.0, 'None', now() - interval '1 hour',
                    now() + interval '23 hours', false)
            """
        )
        await conn.execute("SELECT rebuild_latest_risk()")
        await conn.execute("SELECT refresh_mv_latest_risk()")


def _evento(slug: str, quando: datetime, comuni: tuple[str, ...]) -> VerificaEvento:
    return VerificaEvento(
        slug=slug,
        hazard=HazardType.LANDSLIDE,
        esito="anticipata",
        evento_at=quando,
        precisione_ora="T2",
        luogo="Situville",
        comuni=comuni,
        misura={},
        fonti=({"url": "https://notizie.example.it/a"}, {"testata": "senza url"}),
    )


async def test_tempi_per_pericolo(reset_db: None, pg_pool: object) -> None:
    await _seed()
    tempi = await comune_risk.comune_timing(ISTAT)
    assert set(tempi) == {"landslide"}
    frana = tempi["landslide"]
    assert frana["computed_at"] is not None and frana["forecast_run_at"] is not None
    assert frana["forecast_unmeasured_cells"] == 1


async def test_verifiche_del_comune_nella_finestra(reset_db: None, pg_pool: object) -> None:
    await _seed()
    adesso = datetime.now(UTC)
    await upsert(_evento("dentro", adesso - timedelta(days=3), (ISTAT,)))
    await upsert(_evento("vecchio", adesso - timedelta(days=400), (ISTAT,)))
    await upsert(_evento("altrove", adesso - timedelta(days=3), ("999102",)))
    righe = await verifiche_eventi_repo.per_comune(
        ISTAT, dal=adesso - timedelta(days=365), al=adesso
    )
    assert [r["slug"] for r in righe] == ["dentro"]
    assert righe[0]["source_urls"] == ["https://notizie.example.it/a"]


async def test_situazione_completa_e_valida(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    await _seed()
    await upsert(_evento("dentro", datetime.now(UTC) - timedelta(days=3), (ISTAT,)))
    monkeypatch.setenv("PUBBLICO__URL", "https://limen.example.it")
    monkeypatch.setenv("OPENDECISION__PUBLIC_URL", "")
    s = await load_situation(ISTAT, settings=Settings())
    assert s is not None
    frana = next(h for h in s.hazards if h.hazard == "landslide")
    assert frana.current.level == "Moderate" and frana.current.score == 0.44
    assert frana.forecast_72h is not None and frana.forecast_72h.level == "High"
    assert frana.forecast_unmeasured_cells == 1
    assert [e.slug for e in s.verified_events] == ["dentro"]
    jsonschema.validate(s.model_dump(mode="json"), json.loads(SCHEMA.read_text("utf-8")))
    assert await load_situation("999999", settings=Settings()) is None
