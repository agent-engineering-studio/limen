"""Comparazione statica FR con HRL (#1061), da export locale, senza DB/rete.

Non costituisce una misura della capacità di anticipare eventi a 72 ore.
Il risultato resta INCONCLUSIVE per la promozione, indipendentemente da AUC.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from limen_core.susceptibility import SpatialCV, bins, block_bootstrap, spatial_cv

from limen.core import susceptibility_lab as lab

# Protocollo candidato dichiarato prima di osservare risultati. IMD normalizzato;
# IMDC in punti percentuali con segno (solo cambiamento fisico).
EDGES = {
    "density": (0.01, 0.1, 0.3, 0.6),
    "change": (-10.0, -2.0, 0.0, 2.0, 10.0),
}
RANGES = {"density": (0.0, 1.0), "change": (-100.0, 100.0)}


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _eligible_value(
    soil: Mapping[str, Any],
    field: str,
    *,
    min_coverage: float,
    available: bool,
) -> tuple[float | None, str]:
    if not available:
        return None, "release_after_cutoff"
    item = soil.get(field)
    if not isinstance(item, dict):
        return None, "missing"
    value, coverage = _number(item.get("value")), _number(item.get("coverage"))
    if value is None:
        return None, "missing"
    lo, hi = RANGES[field]
    if not lo <= value <= hi:
        return None, "invalid_range"
    if coverage is None or not min_coverage <= coverage <= 1.0:
        return None, "coverage"
    return value, "eligible"


def cross_validate(
    rows: Sequence[lab.LabCell],
    cfg: lab.LabConfig,
    factors: Mapping[str, Callable[[lab.LabCell], str | None]],
) -> SpatialCV:
    return spatial_cv(
        rows,
        position=lambda c: (c.x, c.y),
        label=lambda c: c.landslide,
        fit=lab.fr_fit(factors, cfg.fr.prior),
        block_m=cfg.cv.block_m,
        folds=cfg.cv.folds,
        buffer_blocks=cfg.cv.buffer_blocks,
        seed=cfg.cv.seed,
    )


def _interval(
    cv: SpatialCV,
    cfg: lab.LabConfig,
    *,
    versus: SpatialCV | None = None,
    where: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    result = block_bootstrap(
        cv,
        versus=versus,
        where=where,
        resamples=cfg.bootstrap.resamples,
        level=cfg.bootstrap.level,
        seed=cfg.bootstrap.seed,
    )
    return {
        "value": result.auc,
        "low": result.low,
        "high": result.high,
        "blocks": result.blocks,
        "cases": result.cases,
        "controls": result.controls,
    }


def soil_class(field: str) -> Callable[[lab.LabCell], str | None]:
    of = bins(EDGES[field])

    def classify(c: lab.LabCell) -> str | None:
        return of(_number(c.values.get(f"hrl_{field}")))

    return classify


def in_stratum(cells: Sequence[lab.LabCell], stratum: str) -> Callable[[int], bool]:
    def contains(i: int) -> bool:
        return cells[i].stratum == stratum

    return contains


def comparison(cells: Sequence[lab.LabCell], cfg: lab.LabConfig) -> dict[str, Any]:
    base = lab.fr_factors(cfg.fr)
    variants: dict[str, tuple[str, ...]] = {
        "fr_base": (),
        "fr_density": ("density",),
        "fr_change": ("change",),
        "fr_both": ("density", "change"),
    }
    out: dict[str, Any] = {}
    # Cohort comune: nessun modello si avvantaggia dei dati assenti.
    labels = [c.landslide for c in cells]
    if not cells or not any(labels) or all(labels):
        return {"status": "INCONCLUSIVE", "reason": "one_or_no_classes", "models": out}
    try:
        base_cv = cross_validate(cells, cfg, base)
        for name, additions in variants.items():
            factors = dict(base)
            for field in additions:
                factors[field] = soil_class(field)
            cv = cross_validate(cells, cfg, factors) if additions else base_cv
            if [(h.index, h.fold, h.block) for h in cv.held_out] != [
                (h.index, h.fold, h.block) for h in base_cv.held_out
            ]:
                raise RuntimeError("cohort/fold mismatch")
            scores = [h.score for h in cv.held_out]
            curve = lab.rate_curve(scores, labels)
            out[name] = {
                "auc": _interval(cv, cfg),
                "minus_fr_base": _interval(cv, cfg, versus=base_cv),
                "pr_auc": lab.pr_auc(scores, labels),
                "recall_at_area_share": [
                    {"area_share": s, "recall": lab.capture_at(curve, s)}
                    for s in cfg.rate_curve.area_shares
                ],
                "unscored": sum(s is None for s in scores),
                "strata": {
                    st: {
                        "auc": _interval(cv, cfg, where=in_stratum(cells, st)),
                        "minus_fr_base": _interval(
                            cv, cfg, versus=base_cv, where=in_stratum(cells, st)
                        ),
                    }
                    for st in lab.STRATA
                    if any(c.stratum == st for c in cells)
                },
            }
    except ValueError as exc:
        return {"status": "INCONCLUSIVE", "reason": str(exc), "models": {}}
    return {"status": "EXPLORATORY_ONLY", "models": out}


def evaluate(
    document: Mapping[str, Any], *, cfg: lab.LabConfig, min_coverage: float
) -> dict[str, Any]:
    """Valuta un export con checksum; non interpreta celle ignote come 0."""
    if not 0.0 < min_coverage <= 1.0:
        raise ValueError("min_coverage must be in (0,1]")
    cutoff = date.fromisoformat(document["cutoff"])
    if document.get("truth") not in {"iffi_inventory", "independent_dated"}:
        raise ValueError("truth must declare inventory or independent dated events")
    manifests = document["products"]
    available: dict[str, bool] = {}
    for field in EDGES:
        product = manifests[field]
        digest = product["sha256"]
        if not isinstance(digest, str) or len(digest) != 64:
            raise ValueError(f"{field}: sha256 required")
        int(digest, 16)
        # La data di effettiva disponibilità deve essere comprovata nell'export.
        released = date.fromisoformat(product["release_date"])
        observed = date.fromisoformat(product["available_date"])
        if observed < released:
            raise ValueError(f"{field}: availability before product release")
        available[field] = observed <= cutoff

    counts: dict[str, dict[str, int]] = {field: {} for field in EDGES}
    complete: list[lab.LabCell] = []
    ids: set[str] = set()
    for row in document["cells"]:
        cell_id = row["cell_id"]
        if not isinstance(cell_id, str) or not cell_id or cell_id in ids:
            raise ValueError("empty or duplicate cell id")
        ids.add(cell_id)
        x, y = _number(row["x"]), _number(row["y"])
        if x is None or y is None or not isinstance(row["landslide"], bool):
            raise ValueError("invalid cell position/label")
        if row["stratum"] not in lab.STRATA:
            raise ValueError("invalid IFFI stratum")
        values = dict(row["values"])
        ok = True
        for field in EDGES:
            value, reason = _eligible_value(
                row.get("soil", {}), field, min_coverage=min_coverage, available=available[field]
            )
            counts[field][reason] = counts[field].get(reason, 0) + 1
            values[f"hrl_{field}"] = value
            ok &= value is not None
        if ok:
            complete.append(lab.LabCell(cell_id, x, y, row["landslide"], row["stratum"], values))
    complete.sort(key=lambda c: c.cell_id)
    return {
        "status": "INCONCLUSIVE",
        "scope": "static_spatial_exploration_only_not_72h",
        "truth": document["truth"],
        "cutoff": cutoff.isoformat(),
        "products": manifests,
        "protocol": cfg.model_dump(mode="json"),
        "candidate_edges": EDGES,
        "min_coverage": min_coverage,
        "total_cells": len(ids),
        "common_cells": len(complete),
        "excluded_cells": len(ids) - len(complete),
        "coverage_reasons": counts,
        "comparison": comparison(complete, cfg),
        "limits": [
            "No independent temporal holdout or episode/polygon grouping verified.",
            "Unmapped IFFI cells are not confirmed negatives.",
            "No promotion or change to production S/ML.",
        ],
    }


def attach_artifacts(
    document: dict[str, Any], density: Mapping[str, Any], change: Mapping[str, Any]
) -> dict[str, Any]:
    """Join phase-1 1km artifacts to exactly aligned EPSG:3035 centroids.

    The caller must attest the lab export CRS. Misaligned geometries require
    a separate zonal aggregation; never silently snap the wrong cell.
    """
    if document.get("crs") != "EPSG:3035":
        raise ValueError("lab cells must be EPSG:3035")
    for field, artifact, kind, unit in (
        ("density", density, "density", "percent"),
        ("change", change, "physical_change", "percentage_points"),
    ):
        manifest = artifact["manifest"]
        if (
            artifact["schema_version"] != 1
            or manifest["product"] != kind
            or manifest["unit"] != unit
            or manifest["crs"] != "EPSG:3035"
            or manifest["cell_size_m"] != 1000
        ):
            raise ValueError(f"{field}: incompatible phase-1 artifact")
        product = document["products"][field]
        if any(product[k] != manifest[k] for k in ("release_date", "sha256")):
            raise ValueError(f"{field}: manifest mismatch")
        index: dict[tuple[float, float], Any] = {}
        for cell in artifact["cells"]:
            key = (float(cell["x_min"]) + 500.0, float(cell["y_min"]) + 500.0)
            if key in index:
                raise ValueError(f"{field}: duplicate artifact grid cell")
            index[key] = cell
        for row in document["cells"]:
            item = index.get((row["x"], row["y"]))
            target = row.setdefault("soil", {})
            target.pop(field, None)
            if item is not None and item["eligible"] and item["status"] == "AVAILABLE":
                value = _number(item["mean"])
                target[field] = {
                    "value": value / 100.0 if field == "density" and value is not None else value,
                    "coverage": item["valid_fraction"],
                }
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--min-coverage", type=float, default=0.8)
    parser.add_argument("--density", type=Path)
    parser.add_argument("--change", type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    document = json.loads(raw)
    artifact_hashes: dict[str, str] = {}
    if args.density is not None or args.change is not None:
        if args.density is None or args.change is None:
            parser.error("--density and --change are required together")
        d_raw, c_raw = args.density.read_bytes(), args.change.read_bytes()
        artifact_hashes = {
            "density": hashlib.sha256(d_raw).hexdigest(),
            "change": hashlib.sha256(c_raw).hexdigest(),
        }
        document = attach_artifacts(document, json.loads(d_raw), json.loads(c_raw))
    result = evaluate(document, cfg=lab.config(), min_coverage=args.min_coverage)
    result["sha256_artifacts"] = artifact_hashes
    result["sha256_input"] = hashlib.sha256(raw).hexdigest()
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
