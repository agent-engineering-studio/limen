"""``limen soil-landslides`` (#1061): zonali, stesse celle per tutti, regola di decisione."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from rasterio.transform import from_origin

from limen.cli import soil_landslides as sl
from limen.core import susceptibility_lab as lab
from limen.core.models.risk import CellFeatureBundle, DynamicInputs, RiskLevel, StaticFactors
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import load_regional_thresholds


def test_zonal_media_copertura_e_ignoto() -> None:
    values = np.arange(400.0).reshape(20, 20)
    values[0:10, 0:5] = np.nan
    t = from_origin(5000, 9000, 100, 100)
    out = sl.zonal(
        values,
        t,
        {
            "meta": (5000, 8000, 6000, 9000),
            "sfasata": (6038, 7012, 7038, 8012),  # celle non allineate ai pixel
            "bordo": (6500, 7000, 7500, 8000),
            "fuori": (9000, 1000, 10000, 2000),
        },
    )
    assert out["meta"] == (pytest.approx(float(np.nanmean(values[0:10, 0:10]))), 0.5)
    assert out["sfasata"] == (pytest.approx(values[10:20, 10:20].mean()), 1.0)
    assert out["bordo"][1] == 0.5
    assert "fuori" not in out


def _cell(i: int, *, landslide: bool = False) -> lab.LabCell:
    values: dict[str, float | str | None] = {
        "slope_deg": 12.0,
        "elevation_m": 300.0,
        "twi": 6.0,
        "lithology": "argille",
        "landuse_code": "211",
    }
    x, y = 1000.0 * (i % 60) + 500, 1000.0 * (i // 60) + 500
    return lab.LabCell(f"c{i}", x, y, landslide, "dense", values)


def test_le_celle_senza_copertura_escono_per_tutti() -> None:
    cells = [_cell(i) for i in range(4)]
    soil = {
        "density": {"c0": (0.0, 1.0), "c1": (0.4, 0.79), "c2": (0.4, 0.8)},
        "change": {"c0": (0.0, 1.0), "c1": (0.0, 1.0), "c2": (-1.0, 1.0), "c3": (0.0, 1.0)},
    }
    out = sl.with_soil(cells, soil)
    # Zero è un valore, «non coperta» no.
    assert [(c.cell_id, c.values["hrl_density"]) for c in out] == [("c0", 0.0), ("c2", 0.4)]


def test_misura_una_regione_e_trova_un_segnale_costruito(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = lab.config()
    few = cfg.model_copy(update={"bootstrap": cfg.bootstrap.model_copy(update={"resamples": 20})})
    monkeypatch.setattr(lab, "config", lambda: few)
    cells = [_cell(i, landslide=i % 7 == 0) for i in range(3600)]
    soil = {c.cell_id: (0.5 if c.landslide else 0.0, 1.0) for c in cells}
    region = sl.Region("it-prova", cells, {}, frozenset({"c1", "c2"}), {"franeitalia": 2})
    out = {"aoi": "it-prova", **{truth: sl.measure(region, soil, truth) for truth in sl.TRUTHS}}
    assert out["iffi"]["evaluated"] and out["iffi"]["auc_density"] == pytest.approx(1.0)
    assert sl.outcome(out["iffi"]) == "benefit"
    # Due frane datate non bastano: non valutata, non «nessun beneficio».
    assert out["dated"] == {"cases": 2, "covered": 3600, "evaluated": False}
    assert sl.outcome(out["dated"]) is None
    doc = {
        "regions": [{**out, "cells": 3600}],
        "tiles": {},
        "verdict": sl.verdict([out]),
        "context": sl.context([region], [soil]),
        "dated_sources": region.sources,
    }
    assert [(k["cells"], k["iffi"], k["dated"]) for k in doc["context"]] == [
        (3085, 0, 2),
        (515, 515, 0),
    ]
    text = sl.markdown(doc)
    assert "**Dove (statico): INCONCLUSIVE. Quando (temporale): INCONCLUSIVE.**" in text
    assert "| it-prova | 515 |" in text and "| it-prova | 2 |" in text


def test_pochi_blocchi_non_si_valutano(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = lab.config()
    few = cfg.model_copy(update={"bootstrap": cfg.bootstrap.model_copy(update={"resamples": 5})})
    monkeypatch.setattr(lab, "config", lambda: few)
    cells = [_cell(i, landslide=i % 3 == 0) for i in range(600)]  # 60 x 10 km: 24 blocchi
    soil = {c.cell_id: (0.5 if c.landslide else 0.0, 1.0) for c in cells}
    out = sl.measure(sl.Region("it-prova", cells, {}, frozenset(), {}), soil, "iffi")
    assert out["cases"] == 200 and out["blocks"] == 24
    assert out["evaluated"] is False


def test_le_tessere_scalano_la_densita_non_la_variazione(monkeypatch: pytest.MonkeyPatch) -> None:
    grid = np.full((10, 10), 40.0)
    monkeypatch.setattr(
        sl.compare, "read", lambda path, encoding: (grid, from_origin(0, 1000, 100, 100), None)
    )
    out = sl._tile_soil(Path("campioni"), "E42N24", {"c": (0, 0, 1000, 1000)})
    assert out["density"]["c"] == (pytest.approx(0.4), 1.0)
    assert out["change"]["c"] == (pytest.approx(40.0), 1.0)


def _r(gain: float, low: float, high: float) -> dict[str, Any]:
    return {"evaluated": True, "gain": gain, "low": low, "high": high}


GOOD, SMALL, WORSE = _r(0.02, 0.01, 0.03), _r(0.005, 0.001, 0.009), _r(-0.02, -0.03, -0.01)
MISSING = {"evaluated": False}


@pytest.mark.parametrize(
    ("iffi", "dated", "atteso"),
    [
        ([GOOD] * 10, [GOOD] * 10, "GO"),
        ([GOOD] * 10, [GOOD] * 9 + [WORSE], "NO-GO"),
        ([GOOD] * 6 + [SMALL] * 4, [GOOD] * 10, "NO-GO"),
        ([GOOD] * 10, [GOOD] * 9 + [MISSING], "INCONCLUSIVE"),
        ([SMALL] * 9 + [MISSING], [SMALL] * 9 + [MISSING], "INCONCLUSIVE"),
    ],
)
def test_la_regola_del_protocollo(
    iffi: list[dict[str, Any]], dated: list[dict[str, Any]], atteso: str
) -> None:
    regions = [{"iffi": a, "dated": b} for a, b in zip(iffi, dated, strict=True)]
    v = sl.verdict(regions)
    assert v["static"] == atteso
    assert v["temporal"] == "INCONCLUSIVE"


def test_il_solo_asfalto_non_fa_una_frana_nel_motore_di_produzione() -> None:
    engine = MultiFactorScoringEngine(load_regional_thresholds())

    def score(sealed: float | None) -> Any:
        return engine.score(
            CellFeatureBundle(
                aoi_id="it-prova",
                cell_id="c",
                static=StaticFactors(cell_id="c", slope_deg=0.5, imperviousness_norm=sealed),
                dynamic=DynamicInputs(valuation_time=datetime(2026, 12, 26, tzinfo=UTC)),
            )
        )

    assert score(1.0).score == score(0.0).score == score(None).score
    assert score(1.0).level is RiskLevel.None_
