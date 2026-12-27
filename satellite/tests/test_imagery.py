from __future__ import annotations

import numpy as np
import pytest

from limen_satellite import imagery, model
from tests.conftest import EVENT, tiff

GRID = imagery.Grid(32632, 700000, 4900000, 256, 256)


def test_still_water_is_dark_not_missing() -> None:
    """Il difetto della prima prova: il segnale tolto col rumore passava per dato mancante."""
    raw = np.array([[[1, 0, 4000]], [[1, 0, 3500]]])
    db, seen = imagery.read_radar(tiff(raw), (-21.2, -26.1))
    assert seen.tolist() == [[True, False, True]]
    assert db[:, 0, 0].tolist() == pytest.approx([-21.2, -26.1], abs=0.01)
    assert db[:, 0, 1].tolist() == [0, 0]
    assert db[:, 0, 2].tolist() == pytest.approx([-20.0, -25.0], abs=0.01)
    script = imagery.radar_request(GRID, EVENT).body["evalscript"]
    assert "):1;return s.dataMask?[e(s.VV),e(s.VH)]:[0,0]" in script


def test_requests_ask_for_the_measured_product() -> None:
    radar = imagery.radar_request(GRID, EVENT)
    assert radar.body["input"]["data"][0]["processing"]["backCoeff"] == "GAMMA0_TERRAIN"
    assert radar.body["input"]["bounds"]["bbox"] == [700000, 4897440, 702560, 4900000]
    assert radar.pu == pytest.approx(0.833, abs=0.01)
    optical = imagery.optical_request(GRID, EVENT)
    assert optical.body["evalscript"].count('"DN"') == len(imagery.S2_BANDS) + 2


def test_shadow_is_seen_and_clouds_are_not() -> None:
    scene = np.array([[3, 4, 8, 9, 10, 4]])
    valid = np.array([[True, True, True, True, True, False]])
    assert imagery.clear(scene, valid).tolist() == [[True, True, False, False, False, False]]


def test_inputs_are_normalised_with_the_published_numbers() -> None:
    s1 = np.zeros((4, 2, 2, 2), np.float32)
    x = model.inputs("flood", None, s1, np.full((2, 2), 141.786, np.float32))
    assert x["S2L2A"].shape == (1, 12, 4, 2, 2)
    assert x["S2L2A"][0, 0, 0, 0, 0] == pytest.approx(-1223.128 / 2358.709)
    assert x["S1RTC"][0, 0, 0, 0, 0] == pytest.approx(9.98 / 4.24)
    assert abs(float(x["DEM"].max())) < 1e-4
    with pytest.raises(ValueError, match="S1RTC"):
        model.inputs("flood", None, s1[:3], np.zeros((2, 2), np.float32))


def test_wrong_weights_are_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    w = model.WEIGHTS["flood"]
    with pytest.raises(model.WeightsError, match="missing"):
        model.check_weights(tmp_path, "flood")
    (tmp_path / w.file).write_bytes(b"other")
    (tmp_path / w.config).write_text("model: {}")
    with pytest.raises(model.WeightsError, match="fingerprint"):
        model.check_weights(tmp_path, "flood")
