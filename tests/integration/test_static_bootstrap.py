"""Static-bootstrap orchestrator tests.

Seeds a tiny AOI + grid, inserts a few synthetic IFFI/PAI rows, runs
`bootstrap_static_for_aoi`, and asserts the achievable factors are
populated. DEM/CORINE/lithology are documented NULLs.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from shapely.geometry import LineString, MultiPolygon, Point, Polygon

from limen.data.db import acquire
from limen.data.repos.aoi_repo import upsert_aoi
from limen.data.repos.cell_static_factors_repo import count_factors, get_for_cell
from limen.data.repos.dataset_versions_repo import record
from limen.data.repos.flood_repo import FloodHazard
from limen.data.repos.flood_repo import upsert_many as upsert_flood
from limen.data.repos.grid_repo import count_grid_cells, generate_and_store_grid
from limen.data.repos.iffi_repo import IFFILandslide
from limen.data.repos.iffi_repo import upsert_many as upsert_iffi
from limen.data.repos.pai_repo import PAIHazard
from limen.data.repos.pai_repo import upsert_many as upsert_pai
from limen.integrations.osm import sync_osm_infrastructure
from limen.integrations.static_bootstrap import bootstrap_static_for_aoi

pytestmark = pytest.mark.integration

_AOI = Polygon(
    [
        (16.86, 41.12),
        (16.92, 41.12),
        (16.92, 41.17),
        (16.86, 41.17),
        (16.86, 41.12),
    ]
)

_AOI_ID = "test-bootstrap-bari"

# IFFI point near (16.88, 41.14)
_IFFI_NEAR = IFFILandslide(
    id="iffi-near",
    movement_type="scivolamento",
    state="attivo",
    velocity_class=None,
    occurrence_date=None,
    geom=Point(16.88, 41.14),
    attributes={"src": "test"},
)
# Far enough that no cell should be within 500m of it
_IFFI_FAR = IFFILandslide(
    id="iffi-far",
    movement_type="colata",
    state="quiescente",
    velocity_class=None,
    occurrence_date=None,
    geom=Point(16.95, 41.20),
    attributes={"src": "test"},
)

# PAI polygon covering roughly the south-west quadrant
_PAI_P3 = PAIHazard(
    id="pai-p3",
    hazard_class="P3",
    authority="test",
    geom=MultiPolygon(
        [
            Polygon(
                [
                    (16.86, 41.12),
                    (16.89, 41.12),
                    (16.89, 41.14),
                    (16.86, 41.14),
                    (16.86, 41.12),
                ]
            )
        ]
    ),
    attributes={"src": "test"},
)


async def _seed(reset_db: None) -> None:
    await upsert_aoi(id=_AOI_ID, name="test bootstrap", kind="test", geom=_AOI)
    await generate_and_store_grid(_AOI_ID)
    await upsert_iffi([_IFFI_NEAR, _IFFI_FAR])
    await upsert_pai([_PAI_P3])


async def test_bootstrap_populates_cells(reset_db: None) -> None:
    await _seed(reset_db)
    total_cells = await count_grid_cells(_AOI_ID)
    assert total_cells > 0

    result = await bootstrap_static_for_aoi(_AOI_ID)
    assert result.cells_with_factors == total_cells
    assert await count_factors() == total_cells


async def test_bootstrap_computes_iffi_density_and_distance(reset_db: None) -> None:
    """At least one cell sits near the IFFI point and should have density >= 1."""
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT MAX(iffi_density_500) AS max_density,
                   MIN(distance_to_iffi_m) AS min_distance,
                   COUNT(*) FILTER (WHERE iffi_density_500 IS NOT NULL) AS rows_with_density
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert row is not None
    assert int(row["rows_with_density"]) > 0
    assert float(row["max_density"]) >= 1.0
    assert row["min_distance"] is not None
    assert float(row["min_distance"]) < 1_000.0  # at least one cell is within 1 km of an IFFI


async def test_bootstrap_writes_pai_class_norm(reset_db: None) -> None:
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT MAX(pai_class_norm) AS max_pai,
                   COUNT(*) FILTER (WHERE pai_class_norm IS NOT NULL) AS rows_with_pai
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert row is not None
    assert int(row["rows_with_pai"]) > 0
    # P3 → 0.80 normalised
    assert float(row["max_pai"]) == pytest.approx(0.80)


async def test_pai_upsert_keeps_the_subdivided_companion_in_lockstep(reset_db: None) -> None:
    """L'aggregazione per cella legge `pai_hazard_subdiv`, non il mosaico grezzo.

    Il mosaico nazionale ha 36 poligoni sopra i 100.000 vertici (il peggiore a
    1,3 milioni) i cui bbox coprono migliaia di celle: sul grezzo la stessa
    aggregazione costava 5.878 ms per 200 celle contro 133 ms sulla tabella
    suddivisa, e sfondava il timeout di 900 s (migrazione 038).
    """
    await _seed(reset_db)
    async with acquire() as conn:
        parti = await conn.fetchval(
            "SELECT count(*) FROM pai_hazard_subdiv WHERE id = $1", _PAI_P3.id
        )
    assert int(parti) >= 1


async def test_bootstrap_backfills_pai_subdiv(reset_db: None) -> None:
    """Righe entrate prima della migrazione 038 (solo `pai_hazard`) si sanano."""
    await _seed(reset_db)
    async with acquire() as conn:
        # Simula la riga vecchia: presente nel grezzo, assente nel suddiviso.
        await conn.execute("DELETE FROM pai_hazard_subdiv WHERE id = $1", _PAI_P3.id)
        await conn.execute(
            "UPDATE cell_static_factors SET pai_class_norm = NULL "
            "WHERE cell_id IN (SELECT id FROM grid_cells WHERE aoi_id = $1)",
            _AOI_ID,
        )
    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        parti = await conn.fetchval(
            "SELECT count(*) FROM pai_hazard_subdiv WHERE id = $1", _PAI_P3.id
        )
        max_pai = await conn.fetchval(
            """
            SELECT MAX(pai_class_norm)
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert int(parti) >= 1
    assert float(max_pai) == pytest.approx(0.80)


_FLOOD_GEOM = MultiPolygon(
    [
        Polygon(
            [
                (16.89, 41.14),
                (16.92, 41.14),
                (16.92, 41.17),
                (16.89, 41.17),
                (16.89, 41.14),
            ]
        )
    ]
)


async def test_bootstrap_writes_flood_hazard_from_subdiv(reset_db: None) -> None:
    """Repo upsert keeps flood_hazard_subdiv in lockstep; aggregation reads it."""
    await _seed(reset_db)
    await upsert_flood(
        [
            FloodHazard(
                id="flood-p2", hazard_class="P2", geom=_FLOOD_GEOM, attributes={"src": "test"}
            )
        ]
    )
    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        subdiv = await conn.fetchval(
            "SELECT count(*) FROM flood_hazard_subdiv WHERE id = 'flood-p2'"
        )
        row = await conn.fetchrow(
            """
            SELECT MAX(flood_hazard_norm) AS max_flood,
                   COUNT(*) FILTER (WHERE flood_hazard_norm IS NOT NULL) AS rows_with_flood
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert int(subdiv) >= 1
    assert row is not None
    assert int(row["rows_with_flood"]) > 0
    # P2 → 0.60 normalised (PAI_CLASS_TO_NORM ladder)
    assert float(row["max_flood"]) == pytest.approx(0.60)


async def test_bootstrap_backfills_flood_subdiv(reset_db: None) -> None:
    """Rows inserted before migration 014 (raw flood_hazard only) get healed."""
    await _seed(reset_db)
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO flood_hazard (id, hazard_class, hazard_class_norm, geom)
            VALUES ('flood-legacy', 'P3', 0.80, ST_SetSRID($1::geometry, 4326))
            """,
            _FLOOD_GEOM,
        )
    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        subdiv = await conn.fetchval(
            "SELECT count(*) FROM flood_hazard_subdiv WHERE id = 'flood-legacy'"
        )
        max_flood = await conn.fetchval(
            """
            SELECT MAX(flood_hazard_norm)
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert int(subdiv) >= 1
    assert float(max_flood) == pytest.approx(0.80)


async def test_bootstrap_leaves_dem_fields_null(reset_db: None) -> None:
    """DEM/CORINE/lithology not wired up yet — must remain NULL, not crash."""
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    cells = await count_grid_cells(_AOI_ID)
    async with acquire() as conn:
        sample_id = await conn.fetchval(
            "SELECT id FROM grid_cells WHERE aoi_id = $1 LIMIT 1", _AOI_ID
        )
    assert cells > 0
    assert sample_id is not None

    factors = await get_for_cell(str(sample_id))
    assert factors is not None
    assert factors.slope_deg is None
    assert factors.aspect_deg is None
    assert factors.elevation_m is None
    assert factors.twi is None
    assert factors.landuse_code is None
    assert factors.lithology is None


async def test_osm_sync_and_distances(reset_db: None, tmp_path: Path) -> None:
    """OSM network loaded from vector files → per-cell road/rail distances."""
    import geopandas as gpd

    await _seed(reset_db)

    # A primary road crossing the AOI north-south and a railway well
    # outside it (~45 km east) but under the 50 km cap.
    roads_path = tmp_path / "roads.gpkg"
    gpd.GeoDataFrame(
        {"highway": ["primary"]},
        geometry=[LineString([(16.88, 41.10), (16.88, 41.19)])],
        crs="EPSG:4326",
    ).to_file(roads_path)
    rails_path = tmp_path / "rails.gpkg"
    gpd.GeoDataFrame(
        {"dummy": [1]},
        geometry=[LineString([(17.40, 41.10), (17.40, 41.19)])],
        crs="EPSG:4326",
    ).to_file(rails_path)

    written = await sync_osm_infrastructure(roads_path=roads_path, railways_path=rails_path)
    assert written == 2

    await bootstrap_static_for_aoi(_AOI_ID)

    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT MIN(distance_to_road_m) AS min_road,
                   MIN(distance_to_rail_m) AS min_rail,
                   COUNT(*) FILTER (WHERE distance_to_road_m IS NULL) AS null_road
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
        near_class = await conn.fetchval(
            """
            SELECT c.nearest_road_class
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            ORDER BY c.distance_to_road_m ASC
            LIMIT 1
            """,
            _AOI_ID,
        )
    assert row is not None
    assert int(row["null_road"]) == 0
    # The road crosses the AOI: the nearest cell centroid sits within ~1 km.
    assert float(row["min_road"]) < 1_500.0
    # The railway is ~40+ km east: far, but below the 50 km cap.
    assert 20_000.0 < float(row["min_rail"]) < 50_000.0
    assert near_class == "primary"


async def test_osm_unset_leaves_distances_null(
    reset_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No LIMEN_OSM_* files → clean no-op, distance columns stay NULL."""
    monkeypatch.delenv("LIMEN_OSM_ROADS", raising=False)
    monkeypatch.delenv("LIMEN_OSM_RAILWAYS", raising=False)
    await _seed(reset_db)
    written = await sync_osm_infrastructure()
    assert written == 0

    await bootstrap_static_for_aoi(_AOI_ID)
    async with acquire() as conn:
        non_null = await conn.fetchval(
            """
            SELECT COUNT(*) FILTER (
                WHERE distance_to_road_m IS NOT NULL OR distance_to_rail_m IS NOT NULL
            )
            FROM cell_static_factors c
            JOIN grid_cells g ON g.id = c.cell_id
            WHERE g.aoi_id = $1
            """,
            _AOI_ID,
        )
    assert int(non_null) == 0


async def test_data_status_columns_exist_in_the_schema(reset_db: None, pg_pool: object) -> None:
    """Le colonne che il rapporto interroga devono esistere davvero.

    `limen data-status` costruisce le query da una tabella di costanti: una
    rinominata nello schema e non lì diventa un errore SQL alla prima
    esecuzione, cioè esattamente quando qualcuno sta cercando di capire
    perché una mappa è vuota.
    """
    from limen.cli.data_status import LAYERS
    from limen.data.db import acquire

    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'cell_static_factors'"
        )
    present = {str(r["column_name"]) for r in rows}
    missing = {layer.column for layer in LAYERS} - present
    assert not missing, f"colonne dichiarate ma assenti dallo schema: {missing}"


async def test_wui_interface_is_urban_touching_vegetation(reset_db: None, pg_pool: object) -> None:
    """L'interfaccia è urbano **che confina con** vegetazione, non urbano.

    Un isolato circondato da altri isolati non ha bosco da cui prendere fuoco:
    è la distinzione che separa questo termine dal `near_urban` che le frane
    già usano.

    L'adiacenza si legge da `row_idx`/`col_idx` invece che da `ST_Intersects`:
    la griglia è regolare, quindi due celle confinano se differiscono di al
    più uno su entrambi gli assi. La versione geometrica moriva nel timeout
    del pool — un prodotto cartesiano di test topologici su ~15k celle per
    AOI — e questo test fissa che le due letture diano lo stesso risultato.
    """
    from limen.integrations.static_bootstrap.orchestrator import (
        compute_wui_proximity_for_aoi,
    )

    aoi = "wui-test"
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'WUI','region',"
            "ST_Multi(ST_MakeEnvelope(16.0, 41.0, 16.1, 41.1, 4326)))",
            aoi,
        )
        # Una fila di sette celle contigue da 1 km:
        #   0 urb   1 urb   2 bosco   3 bosco   4 urb   5 urb   6 urb
        # Interfacce: la 1 (tocca la 2) e la 4 (tocca la 3). La 0 e la 5 sono
        # urbane accanto a un'interfaccia ma non lo sono; la 6 dista due celle
        # dalla più vicina, quindi deve valere meno della 0.
        codici = {0: "112", 1: "112", 2: "312", 3: "312", 4: "112", 5: "112", 6: "112"}
        for i, code in codici.items():
            x = 16.0 + i * 0.01
            cid = f"{aoi}|0|{i}"
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,$2,0,$3, ST_MakeEnvelope($4,41.0,$5,41.01,4326), 1.0)",
                cid,
                aoi,
                i,
                x,
                x + 0.01,
            )
            await conn.execute(
                "INSERT INTO cell_static_factors (cell_id, landuse_code) VALUES ($1,$2)",
                cid,
                code,
            )

    await compute_wui_proximity_for_aoi(aoi)

    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT cell_id, wui_proximity_norm FROM cell_static_factors "
            "WHERE cell_id LIKE $1 ORDER BY cell_id",
            f"{aoi}|%",
        )
    valori = {r["cell_id"]: r["wui_proximity_norm"] for r in rows}

    # Ogni cella riceve un valore: NULL significherebbe "non calcolato".
    assert all(v is not None for v in valori.values()), valori
    # Le due interfacce valgono il massimo.
    assert valori[f"{aoi}|0|1"] == 1.0
    assert valori[f"{aoi}|0|4"] == 1.0
    # Il bosco non è interfaccia — è ciò che l'interfaccia tocca — ma le è
    # adiacente, quindi ha prossimità alta senza essere 1.
    assert 0.0 < valori[f"{aoi}|0|2"] < 1.0
    # Urbano accanto a un'interfaccia: positivo, non massimo.
    assert 0.0 < valori[f"{aoi}|0|0"] < 1.0
    # E la prossimità decresce allontanandosi: la 6 dista due celle
    # dall'interfaccia più vicina, la 0 una sola.
    assert valori[f"{aoi}|0|0"] > valori[f"{aoi}|0|6"]


async def test_wui_is_skipped_without_land_cover(reset_db: None, pg_pool: object) -> None:
    """Senza CORINE la colonna resta NULL, che non è 0.

    Zero significherebbe "lontano da qualunque interfaccia" — un'affermazione
    che senza copertura del suolo non si può fare.
    """
    from limen.integrations.static_bootstrap.orchestrator import (
        compute_wui_proximity_for_aoi,
    )

    aoi = "wui-vuoto"
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'WUI','region',"
            "ST_Multi(ST_MakeEnvelope(16.0, 41.0, 16.1, 41.1, 4326)))",
            aoi,
        )
        await conn.execute(
            "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
            "VALUES ($1,$2,0,0, ST_MakeEnvelope(16.0,41.0,16.01,41.01,4326), 1.0)",
            f"{aoi}|0|0",
            aoi,
        )
        await conn.execute("INSERT INTO cell_static_factors (cell_id) VALUES ($1)", f"{aoi}|0|0")

    await compute_wui_proximity_for_aoi(aoi)

    async with acquire() as conn:
        val = await conn.fetchval(
            "SELECT wui_proximity_norm FROM cell_static_factors WHERE cell_id = $1",
            f"{aoi}|0|0",
        )
    assert val is None


async def test_vicinanza_ad_abitati_e_infrastrutture(reset_db: None, pg_pool: object) -> None:
    """`near_urban` / `near_infra` dal bootstrap, non solo dalla migrazione 021 (#473).

    La 021 le riempiva una volta, prima di CORINE su un'installazione nuova:
    `false` ovunque per sempre. Il catalogo conta solo i `true`, così una
    regione mai calcolata risulta «non caricata» e non «niente vicino».
    """
    from limen.config.catalogo_dati import carica_catalogo
    from limen.data.repos import copertura_repo
    from limen.integrations.static_bootstrap.orchestrator import (
        compute_exposure_neighbourhood_for_aoi,
    )

    aoi = "vicinanza-test"
    # Una fila di celle da 0,01°: 0 urbana, 6 strada (122), il resto bosco.
    # Raggio 0,02°: la 2 è vicina all'abitato, la 3 no; la 4 è vicina alla
    # strada, la 3 no.
    codici = {0: "112", 1: "312", 2: "312", 3: "312", 4: "312", 5: "312", 6: "122"}
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'V','region',"
            "ST_Multi(ST_MakeEnvelope(16.0, 41.0, 16.1, 41.1, 4326)))",
            aoi,
        )
        for i, code in codici.items():
            x = 16.0 + i * 0.01
            cid = f"{aoi}|0|{i}"
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,$2,0,$3, ST_MakeEnvelope($4,41.0,$5,41.01,4326), 1.0)",
                cid,
                aoi,
                i,
                x + 0.0005,
                x + 0.0095,
            )
            await conn.execute(
                "INSERT INTO cell_static_factors (cell_id, landuse_code) VALUES ($1,$2)",
                cid,
                code,
            )

    prima = await copertura_repo.leggi(carica_catalogo())
    assert prima.per_regione[aoi]["vicinanza"] == 0

    await compute_exposure_neighbourhood_for_aoi(aoi)

    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT col_idx, near_urban, near_infra FROM cell_static_factors f "
            "JOIN grid_cells g ON g.id = f.cell_id WHERE g.aoi_id = $1",
            aoi,
        )
    urb = {r["col_idx"] for r in rows if r["near_urban"]}
    inf = {r["col_idx"] for r in rows if r["near_infra"]}
    assert urb == {0, 1, 2}
    assert inf == {4, 5, 6}

    dopo = await copertura_repo.leggi(carica_catalogo())
    assert dopo.per_regione[aoi]["vicinanza"] == 3


async def test_vicinanza_non_dipende_dall_ordine_delle_regioni(
    reset_db: None, pg_pool: object
) -> None:
    """Il paese oltre il confine conta anche se la sua regione arriva dopo (#473).

    A passa quando B non ha ancora CORINE, quindi la sua cella di confine resta
    `false`; poi B carica CORINE e passa: deve correggere il confine di A, perché
    l'impronta di A (quella di CORINE) non cambia e A non ripasserebbe più.
    """
    from limen.integrations.static_bootstrap.orchestrator import (
        compute_exposure_neighbourhood_for_aoi,
    )

    async with acquire() as conn:
        for aoi, x0 in (("vic-a", 16.0), ("vic-b", 16.01)):
            await conn.execute(
                "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,$1,'region',"
                "ST_Multi(ST_MakeEnvelope($2, 41.0, $3, 41.01, 4326)))",
                aoi,
                x0,
                x0 + 0.01,
            )
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,$2,0,0, ST_MakeEnvelope($3,41.0,$4,41.01,4326), 1.0)",
                f"{aoi}|0|0",
                aoi,
                x0,
                x0 + 0.01,
            )
        await conn.execute(
            "INSERT INTO cell_static_factors (cell_id, landuse_code) VALUES ('vic-a|0|0', '312')"
        )
        await conn.execute("INSERT INTO cell_static_factors (cell_id) VALUES ('vic-b|0|0')")

    await compute_exposure_neighbourhood_for_aoi("vic-a")
    async with acquire() as conn:
        assert not await conn.fetchval(
            "SELECT near_urban FROM cell_static_factors WHERE cell_id = 'vic-a|0|0'"
        )
        await conn.execute(
            "UPDATE cell_static_factors SET landuse_code = '112' WHERE cell_id = 'vic-b|0|0'"
        )

    await compute_exposure_neighbourhood_for_aoi("vic-b")
    async with acquire() as conn:
        assert await conn.fetchval(
            "SELECT near_urban FROM cell_static_factors WHERE cell_id = 'vic-a|0|0'"
        )


# ---------------------------------------------------------------------------
# Idempotenza sul costo (#101)
# ---------------------------------------------------------------------------


async def test_a_second_run_recomputes_nothing(reset_db: None) -> None:
    """Il criterio di accettazione centrale della #101.

    Prima della #101 il bootstrap era idempotente nel *risultato* ma non nel
    *costo*: ogni passo era un UPDATE su tutte le celle, incondizionato. È il
    motivo per cui non stava dentro `make up` — un'ora e mezza a ogni avvio
    sulle 312.000 celle nazionali.
    """
    await _seed(reset_db)

    first = await bootstrap_static_for_aoi(_AOI_ID)
    assert first.recomputed > 0, "la prima esecuzione deve calcolare qualcosa"

    second = await bootstrap_static_for_aoi(_AOI_ID)
    assert second.recomputed == 0
    assert second.skipped == first.recomputed + first.skipped
    assert "0 ricalcolati" in second.summary
    # I fattori restano quelli: saltare non deve voler dire perdere.
    assert second.cells_with_factors == first.cells_with_factors


async def test_force_recomputes_everything(reset_db: None) -> None:
    """`--force` serve quando cambia il *codice* e non la sorgente, e
    l'impronta non può accorgersene."""
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    forced = await bootstrap_static_for_aoi(_AOI_ID, force=True)
    assert forced.recomputed > 0
    assert "forzato" in forced.summary


async def test_a_changed_source_reruns_only_its_own_step(reset_db: None) -> None:
    """Sostituire una sorgente fa rieseguire **solo** il passo che la usa.

    È l'altra metà del criterio: saltare tutto è facile, saltare il pezzo
    giusto è il punto.
    """
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    # Un IFFI in più cambia l'impronta della sola sorgente IFFI.
    await upsert_iffi(
        [
            IFFILandslide(
                id="iffi-nuovo",
                movement_type="crollo",
                state="attivo",
                velocity_class=None,
                occurrence_date=None,
                geom=Point(16.87, 41.13),
                attributes={"src": "test"},
            )
        ]
    )

    third = await bootstrap_static_for_aoi(_AOI_ID)
    assert third.recomputed == 1, f"atteso un solo passo ricalcolato: {third.summary}"
    assert "iffi" in third.summary


async def test_a_new_aoi_does_not_touch_the_others(reset_db: None) -> None:
    """Aggiungere una regione ne calcola i fattori senza rifare le altre."""
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    other_id = "test-bootstrap-altro"
    await upsert_aoi(
        id=other_id,
        name="altro",
        kind="test",
        geom=Polygon(
            [(17.00, 41.20), (17.04, 41.20), (17.04, 41.24), (17.00, 41.24), (17.00, 41.20)]
        ),
    )
    await generate_and_store_grid(other_id)

    fresh = await bootstrap_static_for_aoi(other_id)
    assert fresh.recomputed > 0

    unchanged = await bootstrap_static_for_aoi(_AOI_ID)
    assert unchanged.recomputed == 0


async def test_le_righe_di_unaltra_regione_non_ricalcolano_la_prima(reset_db: None) -> None:
    """Il sync riempie le tabelle ISPRA una regione alla volta (#407).

    Contate intere, le righe della Puglia cambiavano l'impronta del Molise.
    """
    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)

    lontano = Polygon([(9.0, 45.5), (9.1, 45.5), (9.1, 45.6), (9.0, 45.6), (9.0, 45.5)])
    await upsert_iffi(
        [
            IFFILandslide(
                id="iffi-lombardia",
                movement_type="crollo",
                state="attivo",
                velocity_class=None,
                occurrence_date=None,
                geom=Point(9.05, 45.55),
                attributes={"src": "test"},
            )
        ]
    )
    await upsert_pai(
        [
            PAIHazard(
                id="pai-lombardia",
                hazard_class="P3",
                authority="test",
                geom=MultiPolygon([lontano]),
                attributes={"src": "test"},
            )
        ]
    )
    await upsert_flood(
        [FloodHazard(id="idr-lombardia", hazard_class="P2", geom=MultiPolygon([lontano]))]
    )

    again = await bootstrap_static_for_aoi(_AOI_ID)
    assert again.recomputed == 0, again.summary


async def test_una_nuova_versione_del_sync_ricalcola_solo_il_suo_passo(reset_db: None) -> None:
    """PAI e alluvione si confrontano con la versione che il sync ha scritto per l'AOI."""
    await _seed(reset_db)
    await record(source="geoserver", dataset=f"pai:{_AOI_ID}", version="v1", metadata={})
    await bootstrap_static_for_aoi(_AOI_ID)
    assert (await bootstrap_static_for_aoi(_AOI_ID)).recomputed == 0

    await record(source="geoserver", dataset=f"pai:{_AOI_ID}", version="v2", metadata={})
    again = await bootstrap_static_for_aoi(_AOI_ID)
    assert again.recomputed == 1, again.summary
    assert "pai" in again.summary


async def test_quota_sul_fondo_valle(reset_db: None, pg_pool: object) -> None:
    """La quota della cella meno la più bassa entro tre righe e colonne (#469).

    Dentro la stessa regione, come la misura contro gli eventi EMS; una cella
    senza quota resta NULL, cioè ignota.
    """
    from limen.integrations.static_bootstrap.orchestrator import (
        compute_quota_sul_fondo_for_aoi,
    )

    aoi = "fondo-test"
    quote = {0: 100.0, 1: 140.0, 2: 260.0, 3: 500.0, 4: 520.0, 5: None}
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO aoi (id, name, kind, geom) VALUES ($1,'F','region',"
            "ST_Multi(ST_MakeEnvelope(16.0, 41.0, 16.1, 41.1, 4326)))",
            aoi,
        )
        for i, q in quote.items():
            x = 16.0 + i * 0.01
            cid = f"{aoi}|0|{i}"
            await conn.execute(
                "INSERT INTO grid_cells (id, aoi_id, row_idx, col_idx, geom, area_km2) "
                "VALUES ($1,$2,0,$3, ST_MakeEnvelope($4,41.0,$5,41.01,4326), 1.0)",
                cid,
                aoi,
                i,
                x,
                x + 0.01,
            )
            await conn.execute(
                "INSERT INTO cell_static_factors (cell_id, elevation_m) VALUES ($1,$2)", cid, q
            )

    await compute_quota_sul_fondo_for_aoi(aoi)

    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT col_idx, quota_sul_fondo_m FROM cell_static_factors f "
            "JOIN grid_cells g ON g.id = f.cell_id WHERE g.aoi_id = $1",
            aoi,
        )
    q = {r["col_idx"]: r["quota_sul_fondo_m"] for r in rows}
    assert q[0] == 0.0
    assert q[1] == 40.0
    assert q[2] == 160.0
    assert q[3] == 400.0
    # La 4 vede le colonne 1-5: il minimo è la 1 (140 m); la 0 è fuori finestra.
    assert q[4] == 380.0
    assert q[5] is None


async def test_un_raster_del_suolo_che_non_serve_non_segna_il_passo_come_fatto(
    reset_db: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """File illeggibile o altrove: i valori buoni restano e il giro dopo riprova."""
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    await _seed(reset_db)
    await bootstrap_static_for_aoi(_AOI_ID)
    async with acquire() as conn:
        await conn.execute("UPDATE cell_static_factors SET imperviousness_norm = 0.7")

    raster = tmp_path / "imd.tif"

    def scrivi(ovest: float, nord: float) -> None:
        with rasterio.open(
            raster,
            "w",
            driver="GTiff",
            width=100,
            height=100,
            count=1,
            dtype="uint8",
            crs="EPSG:4326",
            transform=from_origin(ovest, nord, 0.002, 0.002),
        ) as dst:
            dst.write(np.full((100, 100), 40, dtype="uint8"), 1)

    async def valori() -> set[float | None]:
        async with acquire() as conn:
            rows = await conn.fetch("SELECT imperviousness_norm AS v FROM cell_static_factors")
        return {r["v"] for r in rows}

    monkeypatch.setenv("LIMEN_IMPERVIOUSNESS_RASTER", str(raster))
    raster.write_bytes(b"non un raster")
    await bootstrap_static_for_aoi(_AOI_ID)
    assert await valori() == {0.7}

    scrivi(9.0, 46.0)  # un'altra parte d'Italia
    for _ in range(2):
        esito = await bootstrap_static_for_aoi(_AOI_ID)
        assert "imperviousness" in esito.summary
        assert await valori() == {0.7}

    scrivi(16.8, 41.25)
    await bootstrap_static_for_aoi(_AOI_ID)
    assert all(v == pytest.approx(0.4) for v in await valori())

    # CORINE arrivato dopo dice dov'è il mare: la media va rifatta, non creduta fatta.
    corine = tmp_path / "clc.tif"
    corine.write_bytes(raster.read_bytes())
    with rasterio.open(corine, "r+") as dst:
        dst.write(np.full((100, 100), 211, dtype="uint8"), 1)
    async with acquire() as conn:
        await conn.execute("UPDATE cell_static_factors SET imperviousness_norm = 0.7")
    await bootstrap_static_for_aoi(_AOI_ID)
    assert await valori() == {0.7}
    monkeypatch.setenv("LIMEN_CORINE_RASTER", str(corine))
    await bootstrap_static_for_aoi(_AOI_ID)
    assert all(v == pytest.approx(0.4) for v in await valori())

    # E se poi manca, la media buona non si rifà col mare dentro, neanche forzando.
    async with acquire() as conn:
        await conn.execute("UPDATE cell_static_factors SET imperviousness_norm = 0.8")
    monkeypatch.delenv("LIMEN_CORINE_RASTER")
    for force in (False, True):
        await bootstrap_static_for_aoi(_AOI_ID, force=force)
        assert await valori() == {0.8}
