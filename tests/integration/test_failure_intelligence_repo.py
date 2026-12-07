"""Le letture della failure intelligence (#832), contro un Postgres vero."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import failure_intelligence_repo as repo

pytestmark = pytest.mark.integration

AOI = "fi-aoi"
_FATTORI = {"susceptibility": 0.8, "pluvial": 0.9, "fluvial": 0.0, "mapped": True}


async def _seed(adesso: datetime) -> None:
    async with acquire() as conn:
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1, $2)",
            (adesso - timedelta(days=3)).date(),
            (adesso + timedelta(days=1)).date(),
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'FI','region',"
            "ST_Multi(ST_MakeEnvelope(15.0, 41.0, 15.4, 41.2, 4326)))",
            AOI,
        )
        # Due comuni affiancati, una cella per comune.
        for istat, x, cella in (("997001", 15.0, "fi-1"), ("997002", 15.2, "fi-2")):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1,$1,$2,"
                "ST_Multi(ST_MakeEnvelope($3, 41.0, $4, 41.2, 4326)))",
                istat,
                AOI,
                x,
                x + 0.2,
            )
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
                " ($1, $2, 0, $3,"
                " ST_MakeEnvelope($4::float8, 41.09, $4::float8 + 0.01, 41.1, 4326), 1)",
                cella,
                AOI,
                int((x - 15.0) * 10),
                x + 0.19 if cella == "fi-1" else x + 0.0,
            )
            await conn.execute(
                "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)", cella, istat
            )
        evento = adesso - timedelta(hours=2)
        await conn.execute(
            "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at, precisione_ora,"
            " luogo, comuni, geom, precisione_luogo, misura, regione, fonti) VALUES"
            " ('fi-alluvione', 'flood', 'mancata', $1, 'T2', 'FI', '{997001}',"
            "  ST_SetSRID(ST_MakePoint(15.195, 41.095), 4326), 'P1',"
            "  '{\"fondo_classe_max\": \"None\"}'::jsonb, 'Puglia',"
            '  \'[{"testata": "T", "url": "https://x.it"}]\'::jsonb)',
            evento,
        )
        # Una previsione Alto nel comune vicino, 24 h prima e puntata all'evento.
        await conn.execute(
            "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
            " computed_at, horizon, pipeline_version, measured) VALUES"
            " ('fi-2', 'flood', 0.6, 'High', $1::jsonb, $2, '+24h', 'v1', true)",
            json.dumps(_FATTORI),
            evento - timedelta(hours=24),
        )
        # Due allerte: una nel comune dell'evento (esclusa), una nell'altro.
        for cella, quando in (("fi-1", adesso - timedelta(hours=3)), ("fi-2", adesso)):
            await conn.execute(
                "INSERT INTO alert_dispatches (cell_id, aoi_id, level, score, priority,"
                " hazard_type, dispatched_at) VALUES ($1, $2, 'High', 0.72, 1, 'flood', $3)",
                cella,
                AOI,
                quando,
            )
        await conn.execute(
            "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
            " computed_at, horizon, pipeline_version) VALUES"
            " ('fi-2', 'flood', 0.70, 'VeryHigh', $1::jsonb, $2, '24h', 'v1')",
            json.dumps(_FATTORI),
            adesso - timedelta(minutes=30),
        )


async def test_le_tre_letture(reset_db: None, pg_pool: object) -> None:
    adesso = datetime.now(UTC).replace(microsecond=0)
    await _seed(adesso)

    eventi = await repo.verified_events(dal=None, al=None)
    assert [e.slug for e in eventi] == ["fi-alluvione"]
    assert eventi[0].hazard is HazardType.FLOOD
    assert eventi[0].misura == {"fondo_classe_max": "None"}
    # L'atlante (#845): il punto, la regione e le fonti.
    assert (eventi[0].lon, eventi[0].lat) == pytest.approx((15.195, 41.095))
    assert eventi[0].regione == "Puglia"
    assert eventi[0].aoi_id == AOI
    assert eventi[0].fonti == ({"testata": "T", "url": "https://x.it"},)

    vicini = await repo.neighbour_peaks(["fi-alluvione"], radius_km=10, tolerance_h=12)
    v = vicini["fi-alluvione"]
    assert (v.cell, v.cls, v.horizon_h) == ("fi-2", "High", 24)
    assert v.distance_km < 10
    assert await repo.neighbour_peaks(["fi-alluvione"], radius_km=0.1, tolerance_h=12) == {}

    allerte = await repo.alerts_without_event(
        dal=adesso - timedelta(days=1), al=adesso + timedelta(hours=1)
    )
    assert [(a.istat, a.cell) for a in allerte] == [("997002", "fi-2")]
    a = allerte[0]
    assert a.factors == _FATTORI
    assert a.factors_score == pytest.approx(0.70)
    assert a.score == pytest.approx(0.72)
    # Il punto interno del comune 997002 (lon 15.2-15.4, lat 41.0-41.2).
    assert a.lon is not None and 15.2 <= a.lon <= 15.4
    assert a.lat is not None and 41.0 <= a.lat <= 41.2
    assert a.aoi_id == AOI
