"""Research-only paired HRL replay (#1062), using the existing flood backtest.

The input is a frozen, local JSON export. No database or weather calls are
made here. The replay is diagnostic: it cannot authorize a production change.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from limen.core.models.risk import RiskLevel, StaticFactors
from limen.core.scoring.flood.engine import FloodScoringEngine
from limen.core.scoring.regional_thresholds import FloodThresholds


def _instant(value: str) -> datetime:
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("timezone required")
    return result.astimezone(UTC)


def _fraction(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a fraction")
    result = float(value)
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError("fraction outside [0,1]")
    return result


def _manifest(value: Mapping[str, Any]) -> datetime:
    if (
        value["product"] != "density"
        or value["unit"] != "percent"
        or not isinstance(value["reference_end"], int)
        or not re.fullmatch(r"[a-fA-F0-9]{64}", value["sha256"])
    ):
        raise ValueError("density manifest requires reference_end year, percent and SHA-256")
    # The artifact date has no publication hour; conservatively use the
    # next UTC midnight unless a precise independently verified time is given.
    release = date.fromisoformat(value["release_date"])
    conservative = datetime.combine(release + timedelta(days=1), datetime.min.time(), tzinfo=UTC)
    if "available_at" not in value:
        return conservative
    instant = _instant(value["available_at"])
    if instant.date() < release:
        raise ValueError("availability precedes release date")
    return instant


def _days(value: Mapping[str, Any]) -> dict[date, float]:
    result = {date.fromisoformat(day): float(number) for day, number in value.items()}
    if not all(math.isfinite(number) and number >= 0 for number in result.values()):
        raise ValueError("nonfinite or negative meteo value")
    return result


def _variants(thresholds: FloodThresholds) -> dict[str, FloodThresholds]:
    # Only the two explicitly pluvial blocks change. All other thresholds
    # (including GloFAS, gates and risk classes) remain exactly as loaded.
    without_trigger = thresholds.imperviousness.model_copy(update={"max_multiplier": 1.0})
    return {
        "baseline": thresholds,
        "updated": thresholds,
        "without_trigger_amplification": thresholds.model_copy(
            update={"imperviousness": without_trigger}
        ),
        "without_urban_susceptibility": thresholds.model_copy(
            update={"pluvial_susceptibility": None}
        ),
        "without_both": thresholds.model_copy(
            update={"imperviousness": without_trigger, "pluvial_susceptibility": None}
        ),
    }


def evaluate(
    document: Mapping[str, Any],
    thresholds: FloodThresholds,
    alert_level: RiskLevel,
) -> dict[str, Any]:
    """Run paired, issued-only windows, omitting uncovered cases from all variants."""
    # Import lazily to avoid a cycle with the normal backtest entry point.
    from limen.cli.backtest_flood import (
        _metrics,
        _NodeSeries,
        _replay,
        conta_hit,
        metriche_report,
    )

    if document["schema"] != "limen-flood-hrl-replay-v1":
        raise ValueError("unsupported schema")
    min_coverage = _fraction(document["min_coverage"])
    if min_coverage is None or min_coverage <= 0:
        raise ValueError("min_coverage must be positive and fixed before replay")
    minimum_episodes = document["min_episodes"]
    if not isinstance(minimum_episodes, int) or minimum_episodes < 1:
        raise ValueError("min_episodes must be a positive integer")
    baseline_release = _manifest(document["baseline_manifest"])
    updated_release = _manifest(document["updated_manifest"])
    if (
        document["updated_manifest"]["reference_end"]
        <= document["baseline_manifest"]["reference_end"]
    ):
        raise ValueError("candidate must be newer")
    results: list[dict[str, Any]] = []
    identifiers: set[str] = set()
    variants = _variants(thresholds)
    # Episode windows are not merged: that would silently overwrite the
    # occurrence time for a cell affected by more than one event.
    for episode in document["episodes"]:
        identifier = episode["id"]
        if identifier in identifiers:
            raise ValueError("duplicate episode id")
        identifiers.add(identifier)
        start, end = (_instant(episode[key]) for key in ("start", "end"))
        if start > end or start.time() != datetime.min.time() or end.time() != datetime.min.time():
            raise ValueError("episode replay requires UTC midnight window boundaries")
        row: dict[str, Any] = {"id": identifier, "aoi": episode["aoi"], "status": "excluded"}
        results.append(row)
        if episode["kind"] not in ("pluvial", "fluvial_control"):
            row["reason"] = "non eligible event kind"
            continue
        if max(baseline_release, updated_release) > start:
            row["reason"] = "future layer release"
            continue
        # The existing replay uses dates (one issued run/day). Reject incomplete
        # issued coverage rather than counting missing rain as a dry forecast.
        series = [
            _NodeSeries(_days(n["rain_issued"]), {}, _days(n["soil"]), _days(n["discharge_ratio"]))
            for n in episode["nodes"]
        ]
        dates = {start.date() + timedelta(days=index) for index in range((end - start).days + 1)}
        truth_all = {c: _instant(t) for c, t in episode["truth"].items()}
        observed_all = {
            c: [_instant(value) for value in times]
            for c, times in episode["observed"].items()
        }
        baseline_cells: list[tuple[StaticFactors, float, float]] = []
        updated_cells: list[tuple[StaticFactors, float, float]] = []
        cell_node: list[int] = []
        included: set[str] = set()
        seen: set[str] = set()
        municipalities: dict[str, str] = {}
        for cell in episode["cells"]:
            static = StaticFactors.model_validate(cell["static"])
            cid = static.cell_id
            if cid in seen:
                raise ValueError("duplicate cell id in episode")
            seen.add(cid)
            node = cell["node"]
            if not isinstance(node, int) or not 0 <= node < len(series):
                raise ValueError("invalid weather node")
            density = _fraction(cell["updated_density"])
            old_coverage = _fraction(cell["baseline_coverage"])
            new_coverage = _fraction(cell["updated_coverage"])
            if (
                static.imperviousness_norm is None
                or density is None
                or old_coverage is None
                or new_coverage is None
                or min(old_coverage, new_coverage) < min_coverage
                or not dates <= series[node].rain_issued.keys()
            ):
                continue
            included.add(cid)
            municipalities[cid] = str(cell["municipality"])
            coords = (float(cell["lon"]), float(cell["lat"]))
            baseline_cells.append((static, *coords))
            updated_cells.append(
                (static.model_copy(update={"imperviousness_norm": density}), *coords)
            )
            cell_node.append(node)
        if not (truth_all.keys() | observed_all.keys()) <= seen:
            raise ValueError("truth or observation cell not exported")
        truth = {c: t for c, t in truth_all.items() if c in included}
        observed = {c: t for c, t in observed_all.items() if c in included}
        row.update(
            cells=len(included),
            excluded_cells=len(seen - included),
            truth_cells=len(truth),
            excluded_truth_cells=len(truth_all.keys() - included),
        )
        if not truth or not included:
            row["reason"] = "no jointly covered positive truth"
            continue

        quantiles = tuple(
            tuple(n["quantiles"]) if n.get("quantiles") is not None else None
            for n in episode["nodes"]
        )
        per_variant: dict[str, Any] = {}
        row["variants"] = per_variant
        row["status"] = "paired"
        for name, config in variants.items():
            tally = _replay(
                aoi_id=episode["aoi"],
                mode="issued",
                cells=baseline_cells if name == "baseline" else updated_cells,
                cell_node=cell_node,
                series=series,
                truth=truth,
                start=start,
                end=end,
                alert_level=alert_level,
                thresholds=config,
                engine=FloodScoringEngine(config),
                quantili_nodo=quantiles,
            )
            measured = _metrics(
                aoi_id=episode["aoi"],
                mode="issued",
                tally=tally,
                observed=observed,
                cells_scored=len(included),
                window_start=start.date(),
                thresholds=config,
            )
            rates = metriche_report(
                aoi_id=episode["aoi"],
                start=start,
                end=end,
                runs=[measured],
                model_version=str(document["model_version"]),
            )["per_modalita"]["issued"]
            false_cells = measured.celle.false_alarms
            csi_denominator = measured.hits + measured.misses + false_cells
            precision_denominator = measured.hits + false_cells
            rates["cells_false_alarms"] = false_cells
            rates["cells_csi"] = measured.hits / csi_denominator if csi_denominator else None
            rates["cells_precision"] = (
                measured.hits / precision_denominator if precision_denominator else None
            )
            rates["municipalities_truth"] = len({municipalities[c] for c in truth})
            rates["municipalities_alert_days"] = len(
                {(municipalities[c], day) for c, days in tally.alert_days.items() for day in days}
            )
            rates["municipalities_days"] = len(set(municipalities.values())) * len(dates)
            rates["municipalities_hits_by_lead"] = {
                str(hours): len(
                    {
                        municipalities[c]
                        for c in truth
                        if conta_hit({c: truth[c]}, tally.alert_days, lead_max_hours=hours)[0]
                    }
                )
                for hours in (24, 48, 72)
            }
            per_variant[name] = rates

    paired = sum(row["status"] == "paired" for row in results)
    return {
        "schema": document["schema"],
        "scientific_verdict": "INCONCLUSIVE",
        "verdict_reason": (
            "insufficient paired episodes"
            if paired < minimum_episodes
            else "descriptive paired replay; independent gate and uncertainty not evaluated"
        ),
        "paired_episodes": paired,
        "min_episodes": minimum_episodes,
        "min_coverage": min_coverage,
        "baseline_manifest": document["baseline_manifest"],
        "updated_manifest": document["updated_manifest"],
        "model_version": document["model_version"],
        "threshold_config": thresholds.model_dump(mode="json"),
        "alert_level": alert_level.value,
        "episodes": results,
    }


def run_file(path: Path, thresholds: FloodThresholds, alert_level: RiskLevel) -> int:
    """Print an archival JSON result to stdout. Never writes source data."""
    blob = path.read_bytes()
    report = evaluate(json.loads(blob), thresholds, alert_level)
    report["input_sha256"] = hashlib.sha256(blob).hexdigest()
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    return 0
