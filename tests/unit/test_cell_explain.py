"""Le quote dei componenti nella scheda della cella (#841).

Tre cose da difendere: la quota esiste solo dove il motore somma; si divide
con i pesi dello YAML, non con numeri scritti qui; e una riga di un'altra
versione del modello non riceve quote calcolate con pesi che non erano i suoi.
"""

from __future__ import annotations

import pytest

from limen.core.cell_explain import contributions
from limen.core.models.hazard import HazardType
from limen.core.models.risk import ComponentBreakdown, MeteoBreakdown, StaticBreakdown
from limen.core.scoring.regional_thresholds import load_regional_thresholds

_FACTORS = ComponentBreakdown(
    s=0.4,
    m=0.5,
    e=0.0,
    f=0.2,
    h=0.1,
    static_terms=StaticBreakdown(
        susc_ispra=0.0, iffi_density=0.2, slope=0.5, pai=0.3, litho_weight=0.6
    ),
    meteo_terms=MeteoBreakdown(caine_excess=0.1, caine_norm=0.2, api_factor=0.3, soil_factor=0.4),
).factors_payload()


def _versione() -> str:
    return load_regional_thresholds().model_version


def test_landslide_shares_use_the_yaml_weights_and_sum_to_one() -> None:
    out = contributions(HazardType.LANDSLIDE, _FACTORS, {"model_version": _versione()})

    assert out is not None
    w = load_regional_thresholds().weights
    attesi = {"s": 0.4 * w.static, "m": 0.5 * w.meteo, "e": 0.0, "f": 0.2 * w.fire}
    attesi["h"] = 0.1 * w.hydrology
    assert [c.key for c in out.items] == ["s", "m", "e", "f", "h"]
    for c in out.items:
        assert c.weighted == pytest.approx(attesi[c.key])
    assert out.weighted_sum == pytest.approx(sum(attesi.values()))
    assert sum(c.share or 0.0 for c in out.items) == pytest.approx(1.0)
    # Un componente a zero ha quota zero, non «assente».
    assert next(c for c in out.items if c.key == "e").share == 0.0


def test_no_share_when_everything_is_zero() -> None:
    zero = {**_FACTORS, "s": 0.0, "m": 0.0, "e": 0.0, "f": 0.0, "h": 0.0}
    out = contributions(HazardType.LANDSLIDE, zero, {"model_version": _versione()})

    assert out is not None
    assert out.weighted_sum == 0.0
    assert all(c.share is None for c in out.items)


def test_another_model_version_gets_no_shares() -> None:
    """Pesi diversi da quelli con cui la riga è nata darebbero quote inventate."""
    assert contributions(HazardType.LANDSLIDE, _FACTORS, {"model_version": "ml-v2"}) is None
    assert contributions(HazardType.LANDSLIDE, _FACTORS, {}) is None


@pytest.mark.parametrize("hazard", [HazardType.FLOOD, HazardType.WILDFIRE])
def test_multiplicative_hazards_have_no_shares(hazard: HazardType) -> None:
    factors = (
        {"susceptibility": 0.8, "pluvial": 0.1, "fluvial": 0.7}
        if hazard is HazardType.FLOOD
        else {"fwi_norm": 0.9, "fuel": 0.4, "slope": 0.1}
    )
    assert contributions(hazard, factors, {"model_version": "qualunque"}) is None


def test_unreadable_row_gets_no_shares() -> None:
    assert contributions(HazardType.LANDSLIDE, {"s": 0.4}, {"model_version": _versione()}) is None
