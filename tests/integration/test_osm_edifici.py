"""Scuole, ospedali e caserme da OSM (#1127): caricamento, lettura, e i punteggi fermi."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from limen.agents.executors.risk_scoring import RiskScoringExecutor
from limen.agents.executors.static_factors import StaticFactorsExecutor
from limen.core.models.context import MonitoringContext
from limen.data.db import acquire
from limen.data.repos import comune_risk, edifici_repo, exposure_repo
from limen.integrations.osm import sync_osm_edifici

pytestmark = pytest.mark.integration

_AOI = "it-edifici"
_COMUNE = "099002"


def _file(path: Path, punti: list[tuple[int, str, float, float]]) -> Path:
    gpd.GeoDataFrame(
        {"osm_id": [None], "osm_way_id": ["9"], "name": ["Rossi"], "amenity": ["school"]},
        geometry=[box(16.401, 40.001, 16.404, 40.004)],
        crs="EPSG:4326",
    ).to_file(path, layer="aree", driver="GPKG")
    gpd.GeoDataFrame(
        {
            "osm_id": [str(i) for i, *_ in punti],
            "name": [None for _ in punti],
            "other_tags": [f'"amenity"=>"{t}"' for _, t, *_ in punti],
        },
        geometry=[Point(x, y) for *_, x, y in punti],
        crs="EPSG:4326",
    ).to_file(path, layer="punti", driver="GPKG")
    return path


#: Il 2 è dentro l'area della scuola; il 5 nel comune ma fuori da ogni cella; il 6 fuori comune.
_PUNTI = [
    (2, "school", 16.402, 40.002),
    (3, "hospital", 16.402, 40.003),
    (4, "fire_station", 16.415, 40.005),
    (5, "school", 16.45, 40.05),
    (6, "school", 17.5, 41.0),
]


@pytest.fixture()
async def seeded(reset_db: None) -> AsyncIterator[None]:
    riquadro = "ST_Multi(ST_MakeEnvelope(16.4, 40.0, 16.5, 40.1, 4326))"
    async with acquire() as conn:
        await conn.execute(
            f"INSERT INTO aoi (id, name, kind, geom) VALUES ($1, 'E', 'region', {riquadro})", _AOI
        )
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) "
            f"VALUES ($1, 'Edificiano', $2, {riquadro}) ON CONFLICT (istat_code) DO NOTHING",
            _COMUNE,
            _AOI,
        )
        for i, (classe, score, misurata) in enumerate((("High", 0.6, True), ("None", 0.0, False))):
            cella = f"{_AOI}|0|{i}"
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) VALUES "
                "($1, $2, 0, $3, "
                "ST_MakeEnvelope($4::float8, 40.0, $4::float8 + 0.01, 40.01, 4326), 1)",
                cella,
                _AOI,
                i,
                16.4 + i * 0.01,
            )
            await conn.execute(
                "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)", cella, _COMUNE
            )
            await conn.execute(
                "INSERT INTO latest_risk (cell_id, hazard_type, score, class, horizon, "
                "pipeline_version, computed_at, factors, measured) "
                "VALUES ($1, 'landslide', $2, $3, '24h', 'v1', now(), '{}'::jsonb, $4)",
                cella,
                score,
                classe,
                misurata,
            )
    yield


async def _righe() -> list[Any]:
    async with acquire() as conn:
        return list(
            await conn.fetch(
                "SELECT osm_type, osm_id, kind, caricato FROM osm_edifici ORDER BY osm_type, osm_id"
            )
        )


async def test_non_caricato_e_diverso_da_nessuno(seeded: None, tmp_path: Path) -> None:
    prima = await edifici_repo.per_comune(_COMUNE)
    assert prima is not None
    assert (prima["disponibile"], prima["caricato"], prima["edifici"]) == (False, None, None)
    assert await edifici_repo.per_comune("999999") is None


async def test_carica_e_incrocia_con_le_classi(seeded: None, tmp_path: Path) -> None:
    assert await sync_osm_edifici(path=_file(tmp_path / "e.gpkg", _PUNTI)) == 5
    dati = await edifici_repo.per_comune(_COMUNE)
    assert dati is not None
    assert dati["disponibile"] is True
    assert dati["licenza"] == "ODbL"
    assert sorted(
        (e["tipo"], e["nome"], e["cell_id"]) for e in dati["edifici"] if e["cell_id"]
    ) == [
        ("fire_station", None, f"{_AOI}|0|1"),
        ("hospital", None, f"{_AOI}|0|0"),
        ("school", "Rossi", f"{_AOI}|0|0"),
    ]
    assert [e["tipo"] for e in dati["edifici"] if e["cell_id"] is None] == ["school"]
    assert [(c["cell_id"][-1], c["hazard"], c["level"], c["measured"]) for c in dati["classi"]] == [
        ("0", "landslide", "High", True),
        ("1", "landslide", "None", False),
    ]


async def test_lo_stesso_file_non_riscrive_e_uno_nuovo_sostituisce(
    seeded: None, tmp_path: Path
) -> None:
    file = _file(tmp_path / "e.gpkg", _PUNTI)
    await sync_osm_edifici(path=file)
    prima = await _righe()
    assert await sync_osm_edifici(path=file) == 0
    assert await _righe() == prima

    assert await sync_osm_edifici(path=_file(tmp_path / "e2.gpkg", _PUNTI[1:2])) == 2
    assert [(r["osm_type"], r["osm_id"]) for r in await _righe()] == [("node", 3), ("way", 9)]
    # Il file di prima, già nel registro, si ricarica: conta cosa c'è in tabella.
    assert await sync_osm_edifici(path=file) == 5


async def test_con_la_tabella_svuotata_si_ricarica(seeded: None, tmp_path: Path) -> None:
    file = _file(tmp_path / "e.gpkg", _PUNTI)
    await sync_osm_edifici(path=file)
    async with acquire() as conn:
        await conn.execute("DELETE FROM osm_edifici")
    assert await sync_osm_edifici(path=file) == 5


async def test_un_file_rotto_o_assente_lascia_cio_che_c_era(seeded: None, tmp_path: Path) -> None:
    await sync_osm_edifici(path=_file(tmp_path / "e.gpkg", _PUNTI))
    rotto = tmp_path / "rotto.gpkg"
    rotto.write_bytes(b"non un geopackage")
    assert await sync_osm_edifici(path=rotto) == 0
    assert await sync_osm_edifici(path=tmp_path / "manca.gpkg") == 0
    # Una cartella al posto del file: non si legge nemmeno.
    assert await sync_osm_edifici(path=tmp_path) == 0
    vuoto = tmp_path / "vuoto.gpkg"
    for strato, colonne in (
        ("aree", ["osm_id", "osm_way_id", "name", "amenity"]),
        ("punti", ["osm_id", "name", "other_tags"]),
    ):
        gpd.GeoDataFrame({c: [] for c in colonne}, geometry=[], crs="EPSG:4326").to_file(
            vuoto, layer=strato, driver="GPKG", geometry_type="Point"
        )
    assert await sync_osm_edifici(path=vuoto) == 0
    assert len(await _righe()) == 5


async def test_caricato_ma_nessuno_nel_comune_e_un_elenco_vuoto(
    seeded: None, tmp_path: Path
) -> None:
    await sync_osm_edifici(path=_file(tmp_path / "e.gpkg", _PUNTI))
    async with acquire() as conn:
        await conn.execute("DELETE FROM osm_edifici WHERE osm_id <> 6")
    dati = await edifici_repo.per_comune(_COMUNE)
    assert dati is not None
    assert (dati["disponibile"], dati["edifici"], dati["classi"]) == (True, [], [])


async def test_punteggi_e_priorita_non_cambiano(seeded: None, tmp_path: Path) -> None:
    """Il motore vero sulle celle del database, con la tabella vuota e poi piena."""
    celle = [f"{_AOI}|0|0", f"{_AOI}|0|1"]
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO cell_static_factors (cell_id, slope_deg, landuse_code, near_urban) "
            "VALUES ($1, $2, '112', true)",
            [(celle[0], 30.0), (celle[1], 8.0)],
        )

    async def quadro() -> Any:
        await exposure_repo.refresh_exposure_norm()
        ctx = MonitoringContext(
            aoi_id=_AOI,
            valuation_time=datetime(2026, 12, 27, tzinfo=UTC),
            bbox=(16.4, 40.0, 16.5, 40.1),
            cell_ids=celle,
        )
        ctx = await RiskScoringExecutor().run(await StaticFactorsExecutor().run(ctx))
        async with acquire() as conn:
            await conn.execute("REFRESH MATERIALIZED VIEW mv_comune_risk")
        return (
            [(r.cell_id, r.score, r.level, r.breakdown) for r in ctx.cell_results],
            await comune_risk.comune_detail(_COMUNE),
        )

    prima = await quadro()
    assert [r[0] for r in prima[0]] == celle
    assert prima[0][0][1] > 0
    assert prima[1] is not None
    assert await sync_osm_edifici(path=_file(tmp_path / "e.gpkg", _PUNTI)) == 5
    assert await quadro() == prima
