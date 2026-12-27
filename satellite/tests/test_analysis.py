from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest
from copernicus_ems.errors import EmsError
from copernicus_ems.scenes import SENTINEL_2_L2A

from limen_satellite import config, imagery, water
from limen_satellite.analysis import UnitsError, check, max_cost
from tests.conftest import EVENT, NOW, Hub, analysis, ask, scene

RADAR = [scene(-37), scene(-25), scene(-13), scene(-1), scene(3)]
OPTICAL = [scene(d, SENTINEL_2_L2A, 22) for d in (-35, -5, -2, 2, 5)]


async def test_a_flood_is_observed_with_radar_only(hub: Hub) -> None:
    result = await analysis(RADAR, hub).run()
    assert (result.outcome, result.event_km2, result.visible_pct) == ("observed", 0.01, 100)
    assert [i.moment for i in result.images] == ["month_before", "before", "after"]
    assert result.images[2].hours_from_event == 72
    kinds = [b["input"]["data"][0]["type"] for b in hub.bodies]
    assert "sentinel-2-l2a" not in kinds
    assert result.credit is not None
    assert "Sentinel data 2026" in result.credit
    assert "Global Surface Water" in result.credit


async def test_permanent_water_is_not_a_flood(hub: Hub) -> None:
    run = analysis(RADAR, hub, water=lambda g: np.ones((g.height, g.width), bool))
    result = await run.run()
    assert (result.outcome, result.event_km2) == ("observed", 0)
    assert result.caution is not None
    assert "does not prove" in result.caution


async def test_without_the_water_map_no_area_is_given(hub: Hub) -> None:
    def missing(_: object) -> np.ndarray:  # type: ignore[type-arg]
        raise water.WaterMapError("down")

    result = await analysis(RADAR, hub, water=missing).run()
    assert (result.outcome, result.reason) == ("not_observed", "no_permanent_water_map")
    assert result.event_km2 is None
    assert hub.bodies == []


@pytest.mark.parametrize(("days", "reason"), [(4, "not_yet"), (30, "no_pass")])
async def test_no_pass_after_the_event_is_said(hub: Hub, days: int, reason: str) -> None:
    result = await analysis(RADAR[:4], hub, now=EVENT + timedelta(days=days)).run()
    assert (result.outcome, result.reason, result.event_km2) == ("not_observed", reason, None)


async def test_radar_that_does_not_cover_the_area_is_not_dry(hub: Hub) -> None:
    hub.radar_seen = False
    result = await analysis(RADAR, hub).run()
    assert (result.outcome, result.reason) == ("not_observed", "no_pass")


async def test_missing_radar_is_not_called_cloudy() -> None:
    hub = Hub()
    hub.radar_seen = False
    result = await analysis([*RADAR, *OPTICAL], hub, "wildfire").run()
    assert (result.outcome, result.reason) == ("not_observed", "no_pass")


async def test_a_few_pixels_that_round_to_zero_carry_the_warning(hub: Hub) -> None:
    result = await analysis(RADAR, hub, marked=1).run()
    assert result.event_km2 == 0
    assert result.caution is not None
    assert "does not prove" in result.caution


async def test_a_wildfire_needs_a_clear_image() -> None:
    clear = await analysis([*RADAR, *OPTICAL], Hub(), "wildfire").run()
    assert clear.outcome == "observed"
    assert [i.kind for i in clear.images] == ["radar"] * 3 + ["optical"] * 3

    hub = Hub(cloudy_days=("2026-05-12", "2026-05-15"))
    cloudy = await analysis([*RADAR, *OPTICAL], hub, "wildfire").run()
    assert (cloudy.outcome, cloudy.reason) == ("not_observed", "cloudy")
    assert all(b["input"]["data"][0]["type"] == "sentinel-2-l2a" for b in hub.bodies)


async def test_a_cloudy_first_pass_leaves_room_to_the_next() -> None:
    result = await analysis([*RADAR, *OPTICAL], Hub(("2026-05-12",)), "wildfire").run()
    assert result.images[5].acquired_at == EVENT + timedelta(days=5)


async def test_spending_stops_at_the_limit(hub: Hub) -> None:
    run = analysis(RADAR, hub, ask=ask(max_units=2))
    with pytest.raises(UnitsError):
        await run.run()
    assert run.units <= 2


async def test_the_service_limit_holds_whatever_the_caller_allows(hub: Hub) -> None:
    cfg = config.load()
    tight = cfg.model_copy(update={"limits": cfg.limits.model_copy(update={"units": 2})})
    run = analysis(RADAR, hub, ask=ask(max_units=10_000))
    run.cfg = tight
    with pytest.raises(UnitsError):
        await run.run()
    assert run.units <= 2


async def test_a_lost_answer_is_paid_and_asked_again(hub: Hub) -> None:
    real, calls = hub.process, []

    async def flaky(request: dict, *, pu: float = 0.0) -> bytes:  # type: ignore[type-arg]
        calls.append(pu)
        if len(calls) == 1:
            raise EmsError("lost")
        return await real(request, pu=pu)

    hub.process = flaky  # type: ignore[method-assign]
    run = analysis(RADAR, hub)
    result = await run.run()
    assert result.outcome == "observed"
    assert run.units == pytest.approx(sum(calls))


@pytest.mark.parametrize("hazard", ["flood", "wildfire"])
async def test_the_declared_cost_covers_the_whole_run(hazard: str) -> None:
    run = analysis([*RADAR, *OPTICAL], Hub(("2026-05-12",)), hazard)
    await run.run()
    assert run.units <= max_cost(run.ask.hazard, check(run.ask, NOW, run.cfg), run.cfg)


def test_events_out_of_reach_are_refused() -> None:
    cfg = config.load()
    with pytest.raises(ValueError, match="future"):
        check(ask(event_at=NOW + timedelta(days=1)), NOW, cfg)
    with pytest.raises(ValueError, match="archive"):
        check(ask(event_at=EVENT.replace(year=2015)), NOW, cfg)


@pytest.mark.parametrize("hazard", ["flood", "wildfire"])
def test_the_booked_units_are_never_rounded_down(hazard: str) -> None:
    cfg = config.load()
    for rows in range(1, 9):
        for cols in range(1, 9):
            grid = imagery.Grid(epsg=32632, x0=0, y1=0, width=cols * 256, height=rows * 256)
            radar = imagery.radar_request(grid, EVENT).pu
            exact = 3 * radar + imagery.terrain_request(grid).pu + (cfg.attempts - 1) * radar
            assert max_cost(ask(hazard).hazard, grid, cfg) >= exact
