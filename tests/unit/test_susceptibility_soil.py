"""Offline regression fixtures for #1061."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from limen.cli.susceptibility_soil import attach_artifacts, evaluate
from limen.core import susceptibility_lab as lab


def _document() -> dict[str, Any]:
    products = {
        f: {"sha256": "a" * 64, "release_date": "2026-06-11", "available_date": "2026-06-12"}
        for f in ("density", "change")
    }
    cells = []
    for i in range(10):
        for j in range(10):
            # Two classes per block; a synthetic pattern, not observed skill.
            cells.append(
                {
                    "cell_id": f"{i}-{j}",
                    "x": i * 10000 + 500,
                    "y": j * 1000 + 500,
                    "landslide": j % 3 == 0,
                    "stratum": "dense" if i % 2 else "thin",
                    "values": {
                        "slope_deg": 10 + j,
                        "elevation_m": 200,
                        "twi": 5,
                        "lithology": "clay",
                        "landuse_code": "311",
                    },
                    "soil": {
                        "density": {"value": j / 10, "coverage": 1.0},
                        "change": {"value": 2 - j, "coverage": 1.0},
                    },
                }
            )
    return {
        "crs": "EPSG:3035",
        "cutoff": "2026-12-01",
        "truth": "iffi_inventory",
        "products": products,
        "cells": cells,
    }


def _config() -> lab.LabConfig:
    cfg = lab.config()
    return cfg.model_copy(update={"bootstrap": cfg.bootstrap.model_copy(update={"resamples": 10})})


def test_candidate_models_use_common_cohort_and_remain_exploratory() -> None:
    data = _document()
    data["cells"][0]["soil"]["density"] = {"value": 0.0, "coverage": 1.0}
    data["cells"][1]["soil"]["density"]["coverage"] = 0.1
    data["cells"][2]["soil"]["density"]["value"] = None
    data["cells"][3]["soil"]["change"]["value"] = -101.0
    report = evaluate(data, cfg=_config(), min_coverage=0.8)
    assert report["status"] == "INCONCLUSIVE"
    assert report["common_cells"] == 97
    assert report["coverage_reasons"]["density"] == {"eligible": 98, "coverage": 1, "missing": 1}
    assert report["coverage_reasons"]["change"]["invalid_range"] == 1
    models = report["comparison"]["models"]
    assert set(models) == {"fr_base", "fr_density", "fr_change", "fr_both"}
    assert "strata" in models["fr_both"]
    assert models["fr_base"]["minus_fr_base"]["value"] == pytest.approx(0)


def test_later_release_rejected_not_zero() -> None:
    data = _document()
    data["cutoff"] = "2024-12-31"
    report = evaluate(data, cfg=_config(), min_coverage=0.8)
    assert report["common_cells"] == 0
    assert report["coverage_reasons"]["density"] == {"release_after_cutoff": 100}
    assert report["comparison"]["status"] == "INCONCLUSIVE"


def test_duplicate_cell_refused() -> None:
    data = _document()
    data["cells"].append(deepcopy(data["cells"][0]))
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(data, cfg=_config(), min_coverage=0.8)


def _artifact(product: str, unit: str, mean: float) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "manifest": {
            "product": product,
            "unit": unit,
            "crs": "EPSG:3035",
            "cell_size_m": 1000,
            "release_date": "2026-06-11",
            "sha256": "a" * 64,
        },
        "cells": [
            {
                "x_min": 0,
                "y_min": 0,
                "eligible": True,
                "status": "AVAILABLE",
                "mean": mean,
                "valid_fraction": 0.95,
            }
        ],
    }


def test_artifact_join_is_exact_and_density_normalized() -> None:
    data = _document()
    density = _artifact("density", "percent", 50)
    change = _artifact("physical_change", "percentage_points", -2)
    joined = attach_artifacts(data, density, change)
    assert joined["cells"][0]["soil"]["density"]["value"] == 0.5
    assert joined["cells"][0]["soil"]["change"]["value"] == -2
    assert "density" not in joined["cells"][1]["soil"]


def test_artifact_wrong_product_rejected() -> None:
    data = _document()
    with pytest.raises(ValueError, match="incompatible"):
        attach_artifacts(
            data,
            _artifact("density", "percent", 50),
            _artifact("technical_change", "percentage_points", 2),
        )
