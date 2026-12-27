from __future__ import annotations

from datetime import timedelta

import pytest

from limen_satellite import config, search, water
from tests.conftest import BOUNDS, EVENT, scene

CFG = config.load()


def test_the_grid_is_made_of_whole_tiles_around_the_area() -> None:
    grid = search.grid_for(BOUNDS, CFG)
    assert (grid.epsg, grid.width, grid.height) == (32633, 256, 256)
    assert grid.x0 % 10 == 0
    assert grid.y1 % 10 == 0


@pytest.mark.parametrize(
    ("bounds", "why"),
    [((12.0, 44.0, 12.5, 44.5), "at most 400"), ((12.0, 44.0, 12.4, 44.05), "one side")],
)
def test_too_large_is_refused(bounds: search.Bounds, why: str) -> None:
    with pytest.raises(search.AreaError, match=why):
        search.grid_for(bounds, CFG)


def test_radar_dates_come_from_one_orbit() -> None:
    scenes = [scene(-49), scene(-25), scene(-13), scene(-1), scene(-0.5, orbit=44), scene(11)]
    dates = search.radar_dates(search.group(scenes, BOUNDS, 0.9), EVENT, CFG)
    assert dates is not None
    assert [round((p.time - EVENT) / timedelta(days=1)) for p in dates] == [-25, -1, 11]
    assert {p.orbit for p in dates} == {95}


def test_no_pair_from_one_orbit_means_no_dates() -> None:
    scenes = [scene(-1, orbit=44), scene(3)]
    assert search.radar_dates(search.group(scenes, BOUNDS, 0.9), EVENT, CFG) is None


def test_a_pass_that_misses_the_area_does_not_count() -> None:
    assert search.group([scene(1)], (20.0, 40.0, 20.1, 40.1), 0.9) == []


def test_water_tiles_are_named_by_their_upper_left_corner() -> None:
    names = water.tile_names(search.grid_for(BOUNDS, CFG))
    assert [n.rsplit("/", 1)[1] for n in names] == ["seasonality_10E_50Nv1_4_2021.tif"]
