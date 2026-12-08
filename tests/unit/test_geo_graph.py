"""Il grafo di drenaggio su una griglia sintetica, e i segnali a monte (#831)."""

from __future__ import annotations

import argparse
import random
from pathlib import Path
from typing import Any

import pytest

from limen.cli import build_graph, measure_graph
from limen.core.geo_graph import (
    EPSILON_M,
    GraphCell,
    build_flow_graph,
    fill_depressions,
    snap_node,
    topological_order,
    upstream_signal,
)
from limen.data.repos.misure_repo import CellaVerita
from limen.integrations.static_bootstrap import fingerprint

_PASSO_M = 1000.0
_PASSO_GRADI = 0.0125


def _griglia(quote: list[list[float | None]], *, lon0: float = 16.0) -> list[GraphCell]:
    return [
        GraphCell(
            cell_id=f"t|{r}|{c}",
            row=r,
            col=c,
            x=c * _PASSO_M,
            y=-r * _PASSO_M,
            lon=lon0 + c * _PASSO_GRADI,
            lat=41.0 - r * _PASSO_GRADI,
            elevation_m=q,
        )
        for r, riga in enumerate(quote)
        for c, q in enumerate(riga)
    ]


def _valle() -> list[list[float | None]]:
    """Una valle a V che scende verso sud: il fondo è la colonna 2, lo sbocco
    la cella (4, 2) sul bordo sud."""
    return [[float(100 + abs(c - 2) * 20 + (4 - r) * 5) for c in range(5)] for r in range(5)]


def _per_id(cells: list[GraphCell]) -> dict[str, Any]:
    return {e.cell_id: e for e in build_flow_graph(cells, node_spacing=0.1)}


def test_the_valley_drains_along_its_floor_to_the_southern_outlet() -> None:
    archi = _per_id(_griglia(_valle()))

    # Il fondo valle scende verso sud lungo la colonna 2.
    for r in range(1, 4):
        assert archi[f"t|{r}|2"].downstream_cell_id == f"t|{r + 1}|2"
    # I versanti interni scendono verso il fondo (anche in diagonale).
    assert archi["t|2|1"].downstream_cell_id in {"t|2|2", "t|3|2"}
    assert archi["t|2|3"].downstream_cell_id in {"t|2|2", "t|3|2"}
    # Lo sbocco sul bordo raccoglie le nove celle interne più le sue vicine di bordo
    # che drenano in lui.
    sbocco = archi["t|4|2"]
    assert sbocco.downstream_cell_id is None
    assert sbocco.outlet_cell_id == "t|4|2"
    assert sbocco.upstream_cells >= 9
    assert archi["t|1|2"].outlet_cell_id == "t|4|2"


def test_distances_are_metric_and_diagonals_weigh_more() -> None:
    archi = _per_id(_griglia(_valle()))
    dritto = archi["t|2|2"]
    assert dritto.distance_m == pytest.approx(_PASSO_M)
    assert dritto.drop_m == pytest.approx(5.0)
    diagonali = [e for e in archi.values() if e.distance_m and e.distance_m > _PASSO_M]
    assert all(e.distance_m == pytest.approx(_PASSO_M * 2**0.5) for e in diagonali)
    # La lunghezza di deflusso è la somma degli archi fino allo sbocco.
    assert archi["t|1|2"].flow_length_m == pytest.approx(3 * _PASSO_M)


def test_a_pit_is_filled_and_drains_out_instead_of_becoming_an_outlet() -> None:
    quote = _valle()
    quote[2][2] = 50.0  # una conca più bassa di ogni bordo
    cells = _griglia(quote)
    filled = fill_depressions(cells)
    assert filled["t|2|2"] > filled["t|3|2"]
    archi = _per_id(cells)
    interne = [archi[f"t|{r}|{c}"] for r in range(1, 4) for c in range(1, 4)]
    assert all(e.downstream_cell_id is not None for e in interne)
    assert archi["t|2|2"].outlet_cell_id == "t|4|2"
    # Il dislivello vero resta quello del DTM: dalla conca si «risale».
    assert archi["t|2|2"].drop_m is not None and archi["t|2|2"].drop_m < 0


def test_a_flat_drains_by_the_epsilon_and_never_cycles() -> None:
    quote: list[list[float | None]] = [[10.0] * 6 for _ in range(6)]
    cells = _griglia(quote)
    archi = build_flow_graph(cells, node_spacing=0.1)
    downstream = {e.cell_id: e.downstream_cell_id for e in archi}
    assert len(topological_order(downstream)) == 36
    for e in archi:
        _, r, c = e.cell_id.split("|")
        interna = 0 < int(r) < 5 and 0 < int(c) < 5
        assert (e.downstream_cell_id is not None) is interna
    filled = fill_depressions(cells)
    assert max(filled.values()) <= 10.0 + 3 * EPSILON_M + 1e-9


def test_cells_without_elevation_stay_out_and_their_neighbours_become_outlets() -> None:
    quote = _valle()
    quote[2][2] = None
    archi = _per_id(_griglia(quote))
    assert "t|2|2" not in archi
    assert all(e.downstream_cell_id != "t|2|2" for e in archi.values())
    assert len(archi) == 24


def test_upstream_counts_add_up_to_every_cell_once() -> None:
    random.seed(831)
    quote: list[list[float | None]] = [
        [random.uniform(0, 500) for _ in range(12)] for _ in range(10)
    ]
    archi = build_flow_graph(_griglia(quote), node_spacing=0.1)
    sbocchi = [e for e in archi if e.downstream_cell_id is None]
    # Ogni cella sta nel monte di esattamente uno sbocco.
    assert sum(e.upstream_cells + 1 for e in sbocchi) == len(archi)
    for e in archi:
        assert e.outlet_cell_id in {s.cell_id for s in sbocchi}


def test_the_graph_is_deterministic_whatever_the_input_order() -> None:
    random.seed(7)
    quote: list[list[float | None]] = [[random.uniform(0, 50) for _ in range(8)] for _ in range(8)]
    cells = _griglia(quote)
    mescolate = cells[:]
    random.shuffle(mescolate)
    assert build_flow_graph(cells, node_spacing=0.1) == build_flow_graph(
        mescolate, node_spacing=0.1
    )


def test_nodes_snap_to_the_global_glofas_lattice_and_one_channel_per_node() -> None:
    assert snap_node(16.04, 41.06, 0.1) == (16.0, 41.1)
    assert snap_node(16.051, 40.949, 0.1) == (16.1, 40.9)
    archi = build_flow_graph(_griglia(_valle(), lon0=16.0), node_spacing=0.1)
    per_nodo: dict[tuple[float, float], list[Any]] = {}
    for e in archi:
        per_nodo.setdefault((e.node_lon, e.node_lat), []).append(e)
    for gruppo in per_nodo.values():
        canali = [e for e in gruppo if e.node_channel]
        assert len(canali) == 1
        assert canali[0].upstream_cells == max(e.upstream_cells for e in gruppo)


def test_upstream_signal_takes_max_and_mean_of_strictly_upstream_cells() -> None:
    # a → b → d, c → d, d → e (sbocco)
    downstream = {"a": "b", "b": "d", "c": "d", "d": "e", "e": None}
    values = {"a": 10.0, "b": 2.0, "c": 6.0, "d": 1.0}
    segnale = upstream_signal(downstream, values)
    assert segnale["a"].max is None and segnale["a"].mean is None and segnale["a"].count == 0
    assert segnale["b"].max == 10.0 and segnale["b"].count == 1
    assert segnale["d"].max == 10.0
    assert segnale["d"].mean == pytest.approx((10 + 2 + 6) / 3)
    # «e» non ha valore proprio ma vede tutto il monte.
    assert segnale["e"].count == 4
    assert segnale["e"].mean == pytest.approx(19 / 4)


def test_a_cell_without_value_still_passes_its_upstream_on() -> None:
    downstream = {"a": "b", "b": "c", "c": None}
    segnale = upstream_signal(downstream, {"a": 5.0})
    assert segnale["c"].max == 5.0 and segnale["c"].count == 1


def test_a_cycle_is_a_construction_error() -> None:
    with pytest.raises(ValueError, match="ciclo"):
        topological_order({"a": "b", "b": "a"})


def test_features_and_auc_on_a_synthetic_basin() -> None:
    downstream = {"a": "b", "b": "c", "c": None, "x": "y", "y": None}
    values = {"a": 0.9, "b": 0.1, "c": 0.1, "x": 0.1, "y": 0.1}
    counts = {"a": 0, "b": 1, "c": 2, "x": 0, "y": 1}
    features = measure_graph.features_for(downstream, values, counts)
    assert features["self_or_upstream_max"]["c"] == 0.9
    assert "a" not in features["upstream_max"]
    assert features["upstream_cells"]["c"] == 2.0

    truth = [
        CellaVerita(cell_id=c, lon=16.0, lat=41.0, quota=10.0, positiva=c in {"b", "c"})
        for c in downstream
    ]
    per_feature = {r.feature: r for r in measure_graph.evaluate(truth, features)}
    assert per_feature["self"].cells == 5 and per_feature["self"].positives == 2
    # Il monte vede la cella alta a valle di «a»; la cella da sola no.
    assert per_feature["self_or_upstream_max"].auc is not None
    assert per_feature["self"].auc is not None
    assert per_feature["self_or_upstream_max"].auc > per_feature["self"].auc


def test_periods_accept_years_or_dates() -> None:
    assert str(measure_graph.period("2024-2025")[1]) == "2025-12-31"
    dal, al = measure_graph.period("2026-10-01:2026-10-31")
    assert (str(dal), str(al)) == ("2026-10-01", "2026-10-31")
    with pytest.raises(ValueError):
        measure_graph.period("2026-10-31:2026-10-01")


def test_the_report_carries_markdown_and_json() -> None:
    from limen.core.models.hazard import HazardType

    risultati = [measure_graph.FeatureResult("self", 10, 2, 0.61, 3)]
    testo, doc = measure_graph.report(
        hazard=HazardType.FLOOD,
        value="flood_hazard_norm",
        aois=["it-calabria"],
        coverage=0.01,
        graph={"cells": 10, "outlets": 2},
        periods=[("verify 2024-01-01:2025-12-31", risultati)],
    )
    assert "| `self` | 10 | 2 | 0.610 | 3 |" in testo
    assert doc["periods"]["verify 2024-01-01:2025-12-31"][0]["auc"] == 0.61


async def test_build_graph_is_skipped_when_the_dem_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Idempotenza sul costo: seconda corsa con lo stesso DTM, niente lavoro."""
    raster = tmp_path / "dtm.tif"
    raster.write_bytes(b"x" * 64)
    monkeypatch.setenv("LIMEN_DEM_RASTER", str(raster))
    registrate: dict[tuple[str, str], str] = {}

    async def find(source: str, dataset: str, version: str) -> object | None:
        return object() if registrate.get((source, dataset)) == version else None

    async def record(*, source: str, dataset: str, version: str, metadata: object) -> None:
        registrate[(source, dataset)] = version

    async def any_version(dataset: str) -> bool:
        return any(d == dataset for _, d in registrate)

    async def create(aoi_id: str, *, force: bool = False) -> fingerprint.StepGate:
        return fingerprint.StepGate(aoi_id, 25, force=force)

    chiamate: list[str] = []

    async def compute(aoi_id: str) -> int:
        chiamate.append(aoi_id)
        return 25

    monkeypatch.setattr(fingerprint.dataset_versions_repo, "find", find)
    monkeypatch.setattr(fingerprint.dataset_versions_repo, "record", record)
    monkeypatch.setattr(fingerprint, "_any_version_for", any_version)
    monkeypatch.setattr(fingerprint.StepGate, "create", staticmethod(create))
    monkeypatch.setattr(build_graph, "compute_flow_graph_for_aoi", compute)

    await build_graph.build_for_aoi("it-test", force=False)
    gate = await build_graph.build_for_aoi("it-test", force=False)
    assert chiamate == ["it-test"]
    assert gate.outcomes[-1].reason == "sorgente invariata"

    await build_graph.build_for_aoi("it-test", force=True)
    assert chiamate == ["it-test", "it-test"]


async def test_build_graph_without_dem_is_a_clean_skip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_DEM_RASTER", "")

    async def create(aoi_id: str, *, force: bool = False) -> fingerprint.StepGate:
        return fingerprint.StepGate(aoi_id, 25, force=force)

    async def compute(aoi_id: str) -> int:  # pragma: no cover - non deve girare
        raise AssertionError("senza DTM il passo non gira")

    monkeypatch.setattr(fingerprint.StepGate, "create", staticmethod(create))
    monkeypatch.setattr(build_graph, "compute_flow_graph_for_aoi", compute)
    gate = await build_graph.build_for_aoi("it-test", force=False)
    assert gate.outcomes[-1].ran is False


def test_the_cli_registers_both_commands() -> None:
    from limen.cli.main import _build_parser

    parser = _build_parser()
    args = parser.parse_args(["build-graph", "--aoi", "it-calabria", "--force"])
    assert args.aoi == ["it-calabria"] and args.force is True
    args = parser.parse_args(
        [
            "measure-graph",
            "--hazard",
            "flood",
            "--aoi",
            "it-calabria",
            "--value",
            "score",
            "--estimate",
            "2021-2023",
            "--verify",
            "2024-2026",
        ]
    )
    assert isinstance(args, argparse.Namespace) and args.value == "score"
