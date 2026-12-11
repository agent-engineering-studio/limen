"""La situazione di un comune (#768) contro un Postgres vero: i repo che la compongono."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from limen.config.settings import Settings
from limen.core.models.hazard import HazardType
from limen.core.situation import load_area_situation, load_situation
from limen.data.db import acquire
from limen.data.repos import comune_risk, verifiche_eventi_repo
from limen.data.repos.verifiche_eventi_repo import VerificaEvento, upsert

pytestmark = pytest.mark.integration

ISTAT = "999101"
SCHEMA = Path(__file__).parents[2] / "docs" / "contracts" / "situation-1.1.schema.json"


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


async def test_situazione_di_cella_e_regione(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le righe di ``situation_repo`` (1.1, #618): peggiore misurata, non misurati a parte."""
    jsonschema = pytest.importorskip("jsonschema")
    await _seed()
    monkeypatch.setenv("PUBBLICO__URL", "https://limen.example.it")
    schema = json.loads(SCHEMA.read_text("utf-8"))

    cella = await load_area_situation("cell", "it-sit|0|0", settings=Settings())
    assert cella is not None and cella.aoi_id == "it-sit"
    assert cella.object.area is not None and cella.object.area.polygon is not None
    assert cella.object.area.polygon[0] == cella.object.area.polygon[-1]
    per = {h.hazard: h for h in cella.hazards}
    assert per["landslide"].current.level == "Moderate"
    assert per["landslide"].forecast_72h is not None
    assert per["landslide"].forecast_72h.level == "High"
    # Un pericolo abilitato senza riga per la cella è non misurato, non calmo.
    for hazard, h in per.items():
        if hazard != "landslide":
            assert h.current.measured is False and h.current.level is None
    jsonschema.validate(cella.model_dump(mode="json"), schema)

    regione = await load_area_situation("aoi", "it-sit", settings=Settings())
    assert regione is not None and regione.object.label == "Sit"
    assert regione.object.area is not None and regione.object.area.circle is not None
    # Il quadrato di 2° di lato: il cerchio minimo lo contiene (raggio > metà diagonale).
    assert regione.object.area.circle.radius_km > 150
    frana = next(h for h in regione.hazards if h.hazard == "landslide")
    assert (frana.current.level, frana.current.score) == ("Moderate", 0.44)
    assert (frana.current.cells, frana.current.unmeasured_cells) == (2, 0)
    assert frana.forecast_unmeasured_cells == 1
    jsonschema.validate(regione.model_dump(mode="json"), schema)

    from limen.data.repos import situation_repo

    assert await situation_repo.latest_computed_at() is not None
    assert await load_area_situation("cell", "it-sit|9|9", settings=Settings()) is None
    assert await load_area_situation("aoi", "it-nessuna", settings=Settings()) is None
