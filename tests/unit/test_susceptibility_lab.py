"""Il laboratorio di suscettibilità (#824): FR senza fuga di dati, metriche, report."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np
import pytest

from limen.cli import susceptibility_lab as cli
from limen.core import susceptibility_lab as lab
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import load_regional_thresholds
from limen.data.repos.susceptibility_lab_repo import LabRow

YAML = """
version: 1
cv: {block_m: 5000, folds: 4, buffer_blocks: 0, seed: 3}
bootstrap: {resamples: 50, level: 0.9, seed: 1}
fr:
  prior: 1.0
  factors:
    slope: {column: slope_deg, edges: [10, 20, 30]}
    lithology: {column: lithology}
    landuse: {column: landuse_code, prefix: 2}
  variants:
    fr_without_landuse: {drop: [landuse]}
rate_curve: {area_shares: [0.1, 0.5]}
agreement: {classes: 4}
"""


def _cfg(**cv: Any) -> lab.LabConfig:
    cfg = lab.parse_config(YAML)
    return cfg.model_copy(update={"cv": cfg.cv.model_copy(update=cv)}) if cv else cfg


def _cells(n: int = 20, *, unique_block: bool = False) -> list[lab.LabCell]:
    """Una griglia n per n a passo di 1 km: frane dove la pendenza è forte, più un po' di rumore."""
    out: list[lab.LabCell] = []
    for i in range(n):
        for j in range(n):
            slope = float((i * 7 + j * 3) % 45)
            noise = (i * 31 + j * 17) % 11 == 0
            litho = "argille" if (i + j) % 3 == 0 else "calcari"
            landslide = slope >= 30 or noise
            if unique_block and i < 5 and j < 5:
                litho, landslide = "X", True
            out.append(
                lab.LabCell(
                    cell_id=f"c{i:02d}{j:02d}",
                    x=i * 1000.0 + 500.0,
                    y=j * 1000.0 + 500.0,
                    landslide=landslide,
                    stratum="thin" if i < n // 2 else "dense",
                    values={
                        "slope_deg": slope,
                        "lithology": litho,
                        "landuse_code": "311" if j % 2 else "211",
                        "iffi_density_500": 2.0 if landslide else 0.1 * (j % 3),
                        "pai_class_norm": None,
                        "litho_weight": 0.5,
                        "susc_ispra": None,
                    },
                )
            )
    return out


def _fixed(cells: Sequence[lab.LabCell]) -> dict[str, dict[str, float | None]]:
    engine = MultiFactorScoringEngine(load_regional_thresholds())
    return lab.fixed_scores(cells, engine, aoi_id="it-test")


# --------------------------------------------------------------------------- config


def test_the_shipped_protocol_loads() -> None:
    cfg = lab.config()
    assert cfg.cv.folds >= 2
    assert "slope" in cfg.fr.factors
    assert cfg.fr.factors["slope"].edges is not None


@pytest.mark.parametrize(
    "factor",
    [
        "{column: slope_deg}",
        "{column: lithology, edges: [1, 2]}",
        "{column: slope_deg, edges: [10, 5]}",
        "{column: not_a_column}",
    ],
)
def test_a_badly_shaped_factor_is_refused(factor: str) -> None:
    with pytest.raises(ValueError):
        lab.parse_config(YAML.replace("{column: slope_deg, edges: [10, 20, 30]}", factor))


def test_a_variant_must_drop_known_factors_and_not_all_of_them() -> None:
    with pytest.raises(ValueError):
        lab.parse_config(YAML.replace("drop: [landuse]", "drop: [twi]"))
    with pytest.raises(ValueError):
        lab.parse_config(YAML.replace("drop: [landuse]", "drop: [slope, lithology, landuse]"))


def test_the_bins_come_from_the_yaml() -> None:
    cell = _cells(1)[0]
    of = lab.classifier(lab.FactorConfig(column="slope_deg", edges=(10.0,)))
    assert of(cell) == "<10"
    of = lab.classifier(lab.FactorConfig(column="slope_deg", edges=(-1.0,)))
    assert of(cell) == ">=-1"


def test_categories_are_cut_by_prefix_and_unknown_is_none() -> None:
    cell = lab.LabCell("a", 0, 0, False, "dense", {"landuse_code": "311", "lithology": " "})
    assert lab.classifier(lab.FactorConfig(column="landuse_code", prefix=2))(cell) == "31"
    assert lab.classifier(lab.FactorConfig(column="lithology"))(cell) is None
    assert lab.classifier(lab.FactorConfig(column="twi", edges=(1.0,)))(cell) is None


def test_stratum_of() -> None:
    assert lab.stratum_of(True) == "thin"
    assert lab.stratum_of(False) == "dense"
    assert lab.stratum_of(None) == "unknown"


# --------------------------------------------------------------------------- leakage


def test_fr_is_fitted_only_on_training_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    cells = _cells()
    cfg = _cfg(buffer_blocks=1)
    seen: list[set[str]] = []
    real = lab.frequency_ratio

    def spy(rows: Sequence[lab.LabCell], **kw: Any) -> Any:
        seen.append({c.cell_id for c in rows})
        return real(rows, **kw)

    monkeypatch.setattr(lab, "frequency_ratio", spy)
    run = lab.run_lab(cells, cfg, _fixed(cells))

    fr = run.model(lab.FR_MODEL)
    held: dict[int, set[str]] = {}
    blocks: dict[int, set[tuple[int, int]]] = {}
    for h in fr.cv.held_out:
        held.setdefault(h.fold, set()).add(cells[h.index].cell_id)
        blocks.setdefault(h.fold, set()).add(h.block)
    every = {c.cell_id for c in cells}
    in_folds = [s for s in seen if s != every]
    # Un fit per fold e per variante; le tabelle rifatte su tutto sono a parte.
    assert len(in_folds) == cfg.cv.folds * (1 + len(cfg.fr.variants))
    for k, test in held.items():
        near = {(bx + i, by + j) for bx, by in blocks[k] for i in (-1, 0, 1) for j in (-1, 0, 1)}
        near_ids = {
            c.cell_id
            for c in cells
            if (math.floor(c.x / cfg.cv.block_m), math.floor(c.y / cfg.cv.block_m)) in near
        }
        assert near_ids >= test
        # I fit arrivano fold dopo fold, variante dopo variante: quello del fold
        # k non ha visto né le celle di prova né il loro margine.
        for v in range(1 + len(cfg.fr.variants)):
            assert not in_folds[v * cfg.cv.folds + k] & near_ids


def test_a_class_seen_only_in_the_held_out_block_adds_nothing_out_of_fold() -> None:
    cells = _cells(unique_block=True)
    run = lab.run_lab(cells, _cfg(), _fixed(cells))
    fr = run.model(lab.FR_MODEL)
    assert fr.refit is not None
    x = [i for i, c in enumerate(cells) if c.values["lithology"] == "X"]
    # Rifatta su tutto, X è la classe più franosa; fuori dal fold non esiste.
    for i in x:
        oof = fr.cv.held_out[i].score
        assert oof is not None
        assert fr.refit[i] is not None
        assert fr.refit[i] > oof
    assert run.fr_table is not None
    assert run.fr_table.ratios["lithology"]["X"] > 1.0


def test_a_fold_without_landslides_in_training_is_unscored_not_zero() -> None:
    fit = lab.fr_fit(lab.fr_factors(_cfg().fr), 1.0)
    calm = [c for c in _cells() if not c.landslide][:10]
    model = fit(calm)
    assert model(calm[0]) is None


# --------------------------------------------------------------------------- metrics


def test_rate_curve_of_a_perfect_ranking() -> None:
    scores = [4.0, 3.0, 2.0, 1.0]
    labels = [True, True, False, False]
    curve = lab.rate_curve(scores, labels)
    assert curve[0] == (0.0, 0.0)
    assert lab.capture_at(curve, 0.5) == pytest.approx(1.0)
    assert lab.capture_at(curve, 0.25) == pytest.approx(0.5)
    assert lab.area_under(curve) == pytest.approx(0.75)


def test_ties_enter_together_and_unscored_cells_stay_out() -> None:
    curve = lab.rate_curve([1.0, 1.0, None, 0.0], [True, False, True, False])
    assert curve == [(0.0, 0.0), (2 / 3, 1.0), (1.0, 1.0)]
    assert lab.rate_curve([1.0], [False]) == []
    assert lab.capture_at([], 0.1) is None
    assert lab.area_under([]) is None


def test_pr_auc() -> None:
    assert lab.pr_auc([3.0, 2.0, 1.0], [True, False, False]) == pytest.approx(1.0)
    # Frana al secondo posto: precisione 1/2 al suo recall.
    assert lab.pr_auc([3.0, 2.0, 1.0], [False, True, False]) == pytest.approx(0.5)
    assert lab.pr_auc([1.0, 2.0], [True, True]) is None


def test_agreement_on_percentile_classes() -> None:
    a = [float(i) for i in range(20)]
    same = lab.agreement(a, [10 * v for v in a], 4)
    assert same["same_class"] == 1.0
    assert same["weighted_kappa"] == pytest.approx(1.0)
    assert same["spearman"] == pytest.approx(1.0)
    flipped = lab.agreement(a, [-v for v in a], 4)
    assert flipped["spearman"] == pytest.approx(-1.0)
    assert flipped["same_class"] == 0.0
    assert lab.agreement([1.0], [None], 4) == {"cells": 0, "classes": 4}


def test_percentile_classes_keep_ties_together() -> None:
    c = lab.percentile_classes(np.array([0.0, 0.0, 0.0, 1.0]), 2)
    assert c[0] == c[1] == c[2]


# --------------------------------------------------------------------------- production S


def test_production_s_is_the_engine_s_and_drops_iffi_on_request() -> None:
    engine = MultiFactorScoringEngine(load_regional_thresholds())
    cell = _cells()[-1]
    with_iffi = lab.production_s(engine, aoi_id="it-test", cell=cell)
    without = lab.production_s(engine, aoi_id="it-test", cell=cell, with_iffi=False)
    assert 0.0 <= without <= with_iffi <= 1.0
    fixed = _fixed([cell])
    assert fixed[lab.S_MODEL][cell.cell_id] == pytest.approx(with_iffi)
    assert fixed["slope"][cell.cell_id] == cell.values["slope_deg"]


# --------------------------------------------------------------------------- the whole lab


def test_metrics_and_report_cover_every_model_and_stratum() -> None:
    cells = _cells()
    cfg = _cfg()
    run = lab.run_lab(cells, cfg, _fixed(cells))
    data = lab.metrics(run, cfg)
    assert data["cells"] == len(cells)
    assert set(data["models"]) == {*lab.FIXED_MODELS, lab.FR_MODEL, "fr_without_landuse"}
    fr = data["models"][lab.FR_MODEL]
    assert set(fr["groups"]) == {"all", "dense", "thin"}
    assert "minus_s" in fr["groups"]["all"]
    assert "minus_s" not in data["models"][lab.S_MODEL]["groups"]["all"]
    assert fr["groups"]["all"]["auc"]["value"] > 0.5
    assert "success" in fr["rate_curve"]
    assert "success" not in data["models"]["slope"]["rate_curve"]
    assert data["agreement"]["all"]["cells"] == len(cells)
    assert set(data["coverage"]) == set(cfg.fr.factors)

    text = lab.render_markdown(data, aoi_id="it-test", run="abc", cfg=cfg)
    assert "## Limiti" in text
    assert "IFFI scarso" in text
    rows = lab.cell_rows(run)
    assert len(rows) == len(cells)
    assert {"fr", "fr_refit", "s", "stratum", "fold"} <= set(rows[0])


def test_fingerprint_moves_with_the_data() -> None:
    cells = _cells(3)
    a = lab.fingerprint(cells)
    assert a == lab.fingerprint(list(reversed(cells)))
    changed = [*cells[:-1], lab.LabCell(cells[-1].cell_id, 0, 0, True, "dense", {})]
    assert lab.fingerprint(changed) != a
    assert len(lab.run_id(aoi_id="x", config_sha256="a", cells_sha256=a)) == 12


# --------------------------------------------------------------------------- cli


def test_cells_take_the_iffi_stratum_of_their_comune(monkeypatch: pytest.MonkeyPatch) -> None:
    class _A:
        def __init__(self, thin: bool) -> None:
            self.inventario_scarso = thin

    calls: list[str] = []

    def fake(level: str, code: str) -> _A | None:
        calls.append(code)
        return None if code == "000000" else _A(code == "071001")

    monkeypatch.setattr(cli, "affidabilita_iffi", fake)
    rows = [
        LabRow("a", 0, 0, True, "071001", {}),
        LabRow("b", 0, 0, False, "071001", {}),
        LabRow("c", 0, 0, False, "037006", {}),
        LabRow("d", 0, 0, False, None, {}),
        LabRow("e", 0, 0, False, "000000", {}),
    ]
    assert [c.stratum for c in cli.to_cells(rows)] == [
        "thin",
        "thin",
        "dense",
        "unknown",
        "unknown",
    ]
    assert calls.count("071001") == 1


async def test_the_command_wants_one_aoi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cli.AOI_ENV, "")
    assert await cli.run() == 2
    monkeypatch.setenv(cli.AOI_ENV, "it-puglia,it-basilicata")
    assert await cli.run() == 2


async def test_a_bad_seed_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(cli.AOI_ENV, "it-puglia")
    monkeypatch.setenv(cli.SEED_ENV, "abc")
    assert await cli.run() == 2


def test_the_lab_accepts_the_command() -> None:
    from limen.core.lab import ParametriNonValidiError, valida

    ok = {"LIMEN_SUSCEPTIBILITY_LAB_AOI": "it-puglia", "LIMEN_SUSCEPTIBILITY_LAB_SEED": "7"}
    assert valida("susceptibility-lab", ok, []) == ok
    with pytest.raises(ParametriNonValidiError):
        valida("susceptibility-lab", {"LIMEN_SUSCEPTIBILITY_LAB_SEED": "7"}, [])
