"""Il laboratorio di suscettibilità (#824) contro un Postgres vero: celle, verità, file."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from limen.cli import susceptibility_lab as cli
from limen.cli.seed import run as run_seed
from limen.core import susceptibility_lab as lab
from limen.data.db import acquire
from limen.data.repos import susceptibility_lab_repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def _seed() -> int:
    """Fattori su ogni cella e una frana IFFI su una cella ogni sette."""
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO cell_static_factors (cell_id, slope_deg, elevation_m, lithology,
                                             landuse_code, litho_weight, iffi_density_500)
            SELECT id,
                   (abs(hashtext(id)) % 45)::float8,
                   (abs(hashtext(id || 'q')) % 3000)::float8,
                   CASE WHEN abs(hashtext(id)) % 3 = 0 THEN 'argille' ELSE 'calcari' END,
                   CASE WHEN abs(hashtext(id)) % 2 = 0 THEN '311' ELSE '231' END,
                   0.5,
                   (abs(hashtext(id)) % 5)::float8
              FROM grid_cells WHERE aoi_id = $1
            ON CONFLICT (cell_id) DO UPDATE
               SET slope_deg = EXCLUDED.slope_deg, elevation_m = EXCLUDED.elevation_m,
                   lithology = EXCLUDED.lithology, landuse_code = EXCLUDED.landuse_code,
                   litho_weight = EXCLUDED.litho_weight,
                   iffi_density_500 = EXCLUDED.iffi_density_500, twi = NULL
            """,
            SEED_SMALL_AOI,
        )
        await conn.execute(
            """
            INSERT INTO iffi_landslides (id, geom)
            SELECT 'lab-' || id, ST_Buffer(centroid, 0.001)
              FROM grid_cells
             WHERE aoi_id = $1 AND (abs(hashtext(id)) % 45 >= 30 OR abs(hashtext(id)) % 7 = 0)
            """,
            SEED_SMALL_AOI,
        )
        n = await conn.fetchval("SELECT count(*) FROM grid_cells WHERE aoi_id = $1", SEED_SMALL_AOI)
    return int(n)


async def test_the_repo_reads_cells_truth_and_values(reset_db: None, pg_pool: object) -> None:
    n = await _seed()
    rows = await susceptibility_lab_repo.cells(SEED_SMALL_AOI)
    assert len(rows) == n
    assert any(r.landslide for r in rows)
    assert not all(r.landslide for r in rows)
    r = rows[0]
    # EPSG:3035: metri, non gradi.
    assert r.x > 1_000_000 and r.y > 1_000_000
    assert r.values["lithology"] in {"argille", "calcari"}
    assert r.values["twi"] is None
    assert r.values["susc_ispra"] is None


async def test_the_command_writes_report_metrics_manifest_and_cells(
    reset_db: None, pg_pool: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = await _seed()
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    monkeypatch.setenv(cli.AOI_ENV, SEED_SMALL_AOI)
    monkeypatch.setenv(cli.SEED_ENV, "")
    # Qui conta che i file escano completi, non l'ampiezza degli intervalli: con i
    # 500 ricampionamenti del protocollo il test durava 80 secondi in CI.
    cfg = lab.config()
    breve = cfg.bootstrap.model_copy(update={"resamples": 20})
    monkeypatch.setattr(lab, "config", lambda: cfg.model_copy(update={"bootstrap": breve}))
    assert await cli.run() == 0

    metrics = list(tmp_path.glob("*.metriche.json"))
    assert len(metrics) == 1
    data = json.loads(metrics[0].read_text(encoding="utf-8"))
    assert data["aoi"] == SEED_SMALL_AOI
    assert data["cells"] == n
    assert data["models"]["fr"]["groups"]["all"]["auc"]["value"] is not None
    base = metrics[0].name.removesuffix(".metriche.json")
    manifest = json.loads((tmp_path / f"{base}.manifest.json").read_text(encoding="utf-8"))
    assert manifest["run_id"] == data["run_id"]
    assert manifest["missing"]["twi"] == 1.0
    assert (tmp_path / f"{base}.md").read_text(encoding="utf-8").count("## Provenienza") == 1
    with (tmp_path / f"{base}.celle.csv").open(encoding="utf-8") as fh:
        assert sum(1 for _ in csv.DictReader(fh)) == n

    # Sola lettura: niente scritto nelle tabelle del punteggio.
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM risk_assessments") == 0
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM cell_static_factors WHERE s_static IS NOT NULL"
            )
            == 0
        )
