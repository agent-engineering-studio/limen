"""Il riepilogo nazionale del backtest incendio (#479)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from limen.cli import backtest_wildfire as bw
from limen.core.models.risk import RiskLevel


def _m(
    aoi: str, fuochi: int, hit: float, base: float, *, far: float = 0.0, far_misurato: bool = True
) -> bw.WildfireBacktestMetrics:
    return bw.WildfireBacktestMetrics(
        aoi_id=aoi,
        truth_fires=fuochi,
        cells_warned=0,
        hits=0,
        false_alarms=0,
        misses=0,
        hit_rate=hit,
        far=far,
        mean_lead_hours=48.0,
        base_rate=base,
        report_path=None,
        carico_celle=0.05,
        far_misurato=far_misurato,
    )


def test_una_riga_per_regione_e_il_totale_pesato(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bw, "REPORTS_DIR", tmp_path)
    out = bw.write_national_report(
        [
            _m("it-sicilia", 300, 0.80, 0.40, far=0.97),
            _m("it-basilicata", 100, 0.40, 0.20, far=0.99),
            _m("it-valle-d-aosta", 0, 0.0, 0.0, far_misurato=False),
        ],
        start=date(2025, 6, 1),
        end=date(2025, 9, 30),
        alert_level=RiskLevel.High,
    )
    testo = out.read_text(encoding="utf-8")
    assert out.name == "backtest_wildfire_italia_2025-06-01_2025-09-30.md"
    assert "| `it-sicilia` | 300 | 80% | 40% | 2.00x | 5.0% | 97.0% | 48 h |" in testo
    assert "| `it-valle-d-aosta` | 0 | — | — | — | 5.0% | — | — |" in testo
    # Pesato sulle celle bruciate: (300·0,8 + 100·0,4) / 400 = 70 %, non 60 %.
    assert "| **Italia** | **400** | **70%** | **35%** | **2.00x** |" in testo
    assert "## Provenienza" in testo
    # La riga di Basilicata viene prima di Sicilia: ordine per AOI.
    assert testo.index("it-basilicata") < testo.index("it-sicilia")


def test_il_report_di_una_regione_ha_le_metriche_accanto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Il laboratorio legge il ``.metriche.json``, il planner le riceve come prove (#870)."""
    import json

    from limen.cli.lab import risultato

    monkeypatch.setattr(bw, "REPORTS_DIR", tmp_path)
    out = bw.write_report(
        _m("it-liguria", 40, 0.5, 0.25, far=0.9),
        start=date(2024, 6, 1),
        end=date(2024, 9, 30),
        alert_level=RiskLevel.High,
    )
    metriche = json.loads(out.with_suffix(".metriche.json").read_text(encoding="utf-8"))
    per_cella = metriche["per_cella"]
    assert metriche["aoi"] == "it-liguria" and metriche["livello"] == RiskLevel.High.value
    assert per_cella["hit_rate"] == 0.5 and per_cella["far"] == 0.9
    assert per_cella["lift"] == pytest.approx(2.0)
    letto, testo, _ = risultato(tmp_path)
    assert letto == metriche and "it-liguria" in testo


def test_senza_incendi_i_tassi_sono_assenti_non_zero() -> None:
    m = bw.metriche_report(
        _m("it-valle-d-aosta", 0, 0.0, 0.0, far_misurato=False),
        start=date(2025, 6, 1),
        end=date(2025, 9, 30),
        alert_level=RiskLevel.High,
    )["per_cella"]
    assert m["hit_rate"] is None and m["far"] is None and m["lift"] is None
    assert m["base_rate"] is None and m["incendi"] == 0
