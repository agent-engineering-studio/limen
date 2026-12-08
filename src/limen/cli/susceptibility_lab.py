"""``limen susceptibility-lab`` — S di produzione contro frequency ratio, sola lettura (#824).

Variabili:

* ``LIMEN_SUSCEPTIBILITY_LAB_AOI``  — l'AOI (una sola regione); obbligatoria;
* ``LIMEN_SUSCEPTIBILITY_LAB_SEED`` — il seme dei fold, al posto di quello di
  ``config/susceptibility_lab.yaml`` (per ripetere la misura con più semi).

Il protocollo è in ``config/susceptibility_lab.yaml``. Scrive in
``LIMEN_REPORTS_DIR`` (default ``reports/``), con ``<run>`` l'impronta di AOI,
protocollo e celle:

* ``susceptibility_lab_<aoi>_<run>.md`` — il report, con la provenienza;
* ``.metriche.json`` — le metriche (quelle che legge il laboratorio);
* ``.manifest.json`` — AOI, CRS, fold, impronte di protocollo, celle e YAML
  della frana, dati mancanti;
* ``.celle.csv`` — una riga per cella: fold, blocco, verità, strato e il
  punteggio di ogni modello (FR out-of-fold, e la tabella rifatta a parte).

Misura soltanto: non scrive nel database, non tocca il motore né le soglie.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from importlib import resources
from pathlib import Path
from typing import Any

from limen.cli import provenienza
from limen.core import susceptibility_lab as lab
from limen.core.affidabilita_iffi import affidabilita_iffi
from limen.core.logging import get_logger
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import load_regional_thresholds
from limen.data.db import lifespan_pool
from limen.data.repos import susceptibility_lab_repo

log = get_logger(__name__)

AOI_ENV = "LIMEN_SUSCEPTIBILITY_LAB_AOI"
SEED_ENV = "LIMEN_SUSCEPTIBILITY_LAB_SEED"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def to_cells(rows: list[susceptibility_lab_repo.LabRow]) -> list[lab.LabCell]:
    """Le righe del DB con lo strato IFFI del loro comune (giudicato dalla provincia)."""
    thin: dict[str, bool | None] = {}
    out: list[lab.LabCell] = []
    for r in rows:
        if r.istat_code is None:
            judged = None
        else:
            if r.istat_code not in thin:
                a = affidabilita_iffi("comuni", r.istat_code)
                thin[r.istat_code] = None if a is None else a.inventario_scarso
            judged = thin[r.istat_code]
        out.append(
            lab.LabCell(
                cell_id=r.cell_id,
                x=r.x,
                y=r.y,
                landslide=r.landslide,
                stratum=lab.stratum_of(judged),
                values=r.values,
            )
        )
    return out


def _write_cells(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        if not rows:
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


async def run() -> int:
    aoi_id = os.getenv(AOI_ENV, "").strip()
    if not aoi_id or "," in aoi_id:
        log.error("susceptibility_lab.parametri", variabile=AOI_ENV, nota="una sola AOI")
        return 2
    text = lab.config_text()
    cfg = lab.config()
    seed = os.getenv(SEED_ENV, "").strip()
    if seed:
        try:
            cfg = cfg.model_copy(update={"cv": cfg.cv.model_copy(update={"seed": int(seed)})})
        except ValueError:
            log.error("susceptibility_lab.parametri", variabile=SEED_ENV, valore=seed)
            return 2

    async with lifespan_pool():
        rows = await susceptibility_lab_repo.cells(aoi_id)
    cells = to_cells(rows)
    if not cells:
        log.error("susceptibility_lab.vuota", aoi=aoi_id, nota="niente cell_static_factors")
        return 1
    if not any(c.landslide for c in cells) or all(c.landslide for c in cells):
        log.error("susceptibility_lab.senza_contrasto", aoi=aoi_id, celle=len(cells))
        return 1

    engine = MultiFactorScoringEngine(load_regional_thresholds())
    try:
        result = lab.run_lab(cells, cfg, lab.fixed_scores(cells, engine, aoi_id=aoi_id))
    except ValueError as exc:
        log.error("susceptibility_lab.cv", aoi=aoi_id, error=str(exc))
        return 1
    data = lab.metrics(result, cfg)

    config_sha = _sha((text + json.dumps(cfg.cv.model_dump(), sort_keys=True)).encode())
    cells_sha = lab.fingerprint(cells)
    run_id = lab.run_id(aoi_id=aoi_id, config_sha256=config_sha, cells_sha256=cells_sha)
    landslide_yaml = resources.files("limen.config").joinpath("hazards/landslide.yaml").read_bytes()
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "aoi": aoi_id,
        "crs_blocks": "EPSG:3035",
        "crs_storage": "EPSG:4326",
        "unit": "grid_cells (1 km)",
        "truth": "iffi_landslides (cella che tocca una frana)",
        "split": {
            "kind": "spatial_block_cv",
            **cfg.cv.model_dump(),
        },
        "protocol": cfg.model_dump(mode="json"),
        "sha256_protocol": config_sha,
        "sha256_cells": cells_sha,
        "sha256_landslide_yaml": _sha(landslide_yaml),
        "missing": {k: None if v is None else 1.0 - v for k, v in data["coverage"].items()},
        "provenienza": provenienza.provenienza(),
    }
    name = f"susceptibility_lab_{aoi_id}_{run_id}"
    out = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (out / f"{name}.metriche.json").write_text(
        json.dumps({"aoi": aoi_id, "run_id": run_id, **data}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _write_cells(out / f"{name}.celle.csv", lab.cell_rows(result))
    report = provenienza.scrivi_report(
        out / f"{name}.md", lab.render_markdown(data, aoi_id=aoi_id, run=run_id, cfg=cfg)
    )
    groups = data["models"]
    log.info(
        "susceptibility_lab.done",
        report=str(report),
        aoi=aoi_id,
        run=run_id,
        cells=data["cells"],
        landslide_cells=data["landslide_cells"],
        auc_s=groups[lab.S_MODEL]["groups"]["all"]["auc"]["value"],
        auc_fr=groups[lab.FR_MODEL]["groups"]["all"]["auc"]["value"],
    )
    return 0


__all__ = ["AOI_ENV", "SEED_ENV", "run", "to_cells"]
