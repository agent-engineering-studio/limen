"""La parte «rarita» di ``limen measure-radar`` legge lo sweep orario dal database vero (#643)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from limen.cli import misura_radar_rarita as rarita
from limen.core.models.hazard import HazardType
from limen.core.models.risk import CellFeatureBundle, DynamicInputs, StaticFactors
from limen.core.scoring.flood import FloodScoringEngine
from limen.core.scoring.regional_thresholds import FloodThresholds, load_hazard_thresholds
from limen.data.db import acquire

pytestmark = pytest.mark.integration


async def test_solo_le_righe_dello_sweep_dell_alluvione_misurate_e_sopra_moderato(
    reset_db: None, pg_pool: object
) -> None:
    t = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(t, FloodThresholds)
    adesso = datetime.now(UTC).replace(microsecond=0)
    prima = adesso - timedelta(hours=1)
    rara = FloodScoringEngine(t).score(
        CellFeatureBundle(
            aoi_id="it-prova",
            cell_id="c-1",
            static=StaticFactors(cell_id="c-1", flood_hazard_norm=0.8),
            dynamic=DynamicInputs(
                valuation_time=adesso,
                soil_moisture_0_7=0.35,
                flood_rain_observed_mm=5.0,
                flood_rain_observed_years=40.0,
            ),
        )
    )
    fattori = json.dumps(rara.breakdown.factors_payload())
    async with acquire() as conn:
        oggi = await conn.fetchval("SELECT (now() AT TIME ZONE 'Europe/Rome')::date")
        await conn.execute(
            "SELECT ensure_partitions('risk_assessments', $1, $2)", oggi - timedelta(days=2), oggi
        )
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ('it-prova', 'p', 'region',"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('099001', 'p',"
            " 'it-prova', ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))"
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES"
            " ('c-1', 'it-prova', 0, 0, ST_MakeEnvelope(15, 41, 15.01, 41.01, 4326), 1)"
        )
        await conn.execute("INSERT INTO cell_comune (cell_id, istat_code) VALUES ('c-1', '099001')")
        await conn.execute(
            "INSERT INTO cell_static_factors (cell_id, imperviousness_norm) VALUES ('c-1', 0.4)"
        )
        # Una riga sola conta: sweep orario, alluvione, misurata, ≥ Moderato.
        await conn.executemany(
            "INSERT INTO risk_assessments (cell_id, hazard_type, score, class, factors,"
            " computed_at, horizon, pipeline_version, measured)"
            " VALUES ('c-1', $1, $2, $3, $4::jsonb, $5, $6, 'v', $7)",
            [
                ("flood", rara.score, "VeryHigh", fattori, prima, "24h", None),
                ("flood", rara.score, "VeryHigh", fattori, prima, "+24h", None),
                ("flood", 0.1, "Low", fattori, prima, "24h", None),
                ("flood", rara.score, "VeryHigh", fattori, prima, "24h", False),
                ("landslide", 0.9, "VeryHigh", fattori, prima, "24h", None),
            ],
        )
        await conn.execute(
            "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at, precisione_ora,"
            " luogo, comuni, misura) VALUES ('ev', 'flood', 'anticipata', $1, 'T1', 'p',"
            " '{099001}', '{}'::jsonb)",
            adesso,
        )

    righe = await rarita.righe_sweep(oggi - timedelta(days=1), oggi)
    assert len(righe) == 1
    assert righe[0].istat == "099001" and righe[0].imperviousness == pytest.approx(0.4)
    assert righe[0].factors["rain_observed_years"] == 40.0

    conto, esiti, comuni = await rarita.misura(oggi - timedelta(days=1), oggi, t)
    assert (conto.comuni_giorno, conto.righe_decise, comuni) == (1, 1, 1)
    assert [e.slug for e in esiti] == ["ev"] and esiti[0].sopra
