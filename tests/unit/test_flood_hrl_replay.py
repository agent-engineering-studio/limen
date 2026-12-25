"""Offline fixture for #1062; no DB, HTTP, or downloaded HRL rasters."""

from __future__ import annotations

import json

from limen.cli import backtest_flood
from limen.cli.flood_hrl_replay import evaluate
from limen.cli.main import main
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.core.scoring.regional_thresholds import FloodThresholds, load_hazard_thresholds


def _thresholds() -> FloodThresholds:
    result = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(result, FloodThresholds)
    return result


def _document() -> dict:
    return {
        "schema": "limen-flood-hrl-replay-v1",
        "model_version": "synthetic",
        "min_episodes": 30,
        "min_coverage": 0.8,
        "baseline_manifest": {
            "product": "density",
            "reference_end": 2018,
            "unit": "percent",
            "release_date": "2020-01-01",
            "sha256": "a" * 64,
        },
        "updated_manifest": {
            "product": "density",
            "reference_end": 2024,
            "unit": "percent",
            "release_date": "2026-06-11",
            "sha256": "b" * 64,
        },
        "episodes": [
            {
                "id": "synthetic-one",
                "aoi": "it-test",
                "kind": "pluvial",
                "start": "2026-06-12T00:00:00Z",
                "end": "2026-06-12T00:00:00Z",
                "truth": {"hit": "2026-06-12T12:00:00Z", "missing": "2026-06-12T12:00:00Z"},
                "observed": {"dry": ["2026-06-12T12:00:00Z"]},
                "nodes": [
                    {
                        "rain_issued": {"2026-06-12": 200.0},
                        "soil": {"2026-06-12": 0.3},
                        "discharge_ratio": {},
                    }
                ],
                "cells": [
                    {
                        "static": {"cell_id": cid, "slope_deg": 0.0, "imperviousness_norm": 0.0},
                        "node": 0,
                        "municipality": "001001",
                        "lon": 16.0,
                        "lat": 41.0,
                        "updated_density": updated,
                        "baseline_coverage": 1.0,
                        "updated_coverage": 1.0,
                    }
                    for cid, updated in (("hit", 0.4), ("dry", 0.4), ("missing", None))
                ],
            }
        ],
    }


def test_paired_population_keeps_valid_zero_but_excludes_missing() -> None:
    thresholds = _thresholds()
    before = thresholds.model_dump()
    result = evaluate(_document(), thresholds, RiskLevel.Moderate)
    assert result["scientific_verdict"] == "INCONCLUSIVE"
    episode = result["episodes"][0]
    assert episode["cells"] == 2
    assert episode["excluded_truth_cells"] == 1
    assert set(episode["variants"]) == {
        "baseline",
        "updated",
        "without_trigger_amplification",
        "without_urban_susceptibility",
        "without_both",
    }
    assert all(v["celle_vere"] == 1 for v in episode["variants"].values())
    assert thresholds.model_dump() == before


def test_future_release_is_excluded() -> None:
    document = _document()
    document["updated_manifest"]["release_date"] = "2026-06-12"
    episode = evaluate(document, _thresholds(), RiskLevel.Moderate)["episodes"][0]
    assert episode["reason"] == "future layer release"
    assert "variants" not in episode


def test_no_rain_does_not_create_pluvial_alert() -> None:
    document = _document()
    document["episodes"][0]["nodes"][0]["rain_issued"]["2026-06-12"] = 0.0
    variants = evaluate(document, _thresholds(), RiskLevel.Moderate)["episodes"][0]["variants"]
    assert all(
        v["giorni_veri"] == v["giorni_falsi"] == v["da_pioggia"] == 0 for v in variants.values()
    )


def test_no_future_or_incomplete_issued_coverage() -> None:
    document = _document()
    document["episodes"][0]["nodes"][0]["rain_issued"] = {}
    report = evaluate(document, _thresholds(), RiskLevel.Moderate)
    assert report["paired_episodes"] == 0


def test_fluvial_path_unchanged_in_all_variants() -> None:
    document = _document()
    event = document["episodes"][0]
    event["kind"] = "fluvial_control"
    event["nodes"][0]["rain_issued"]["2026-06-12"] = 0.0
    event["nodes"][0]["discharge_ratio"]["2026-06-12"] = 20.0
    for cell in event["cells"]:
        cell["static"]["flood_hazard_norm"] = 1.0
    variants = evaluate(document, _thresholds(), RiskLevel.Moderate)["episodes"][0]["variants"]
    assert all(v == variants["baseline"] for v in variants.values())


def test_cli_mode_precedes_db(tmp_path, monkeypatch, capsys) -> None:
    path = tmp_path / "input.json"
    path.write_text(json.dumps(_document()))

    def fail() -> None:
        raise AssertionError("offline replay accessed DB")

    monkeypatch.setattr(backtest_flood, "lifespan_pool", fail)
    # This test invokes the CLI in pytest's process, unlike a real CLI
    # invocation. Do not bind process-global loggers to the captured stream.
    monkeypatch.setattr("limen.cli.main.configure_logging", lambda **kwargs: None)
    monkeypatch.setattr("limen.cli.main._load_dotenv", lambda: None)
    assert main(["backtest-flood", "--hrl-input", str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["paired_episodes"] == 1
    assert len(result["input_sha256"]) == 64
