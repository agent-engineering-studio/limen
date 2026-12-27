from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest
from copernicus_ems.scenes import SENTINEL_1_GRD, Scene
from rasterio.io import MemoryFile

from limen_satellite import config, imagery
from limen_satellite.analysis import Analysis
from limen_satellite.contract import Ask

EVENT = datetime(2026, 5, 10, 12, tzinfo=UTC)
NOW = EVENT + timedelta(days=30)
#: Un quadrato di circa 2 km vicino a Forlì: una tessera sola del modello.
BOUNDS = (12.03, 44.21, 12.055, 44.228)


def ask(hazard: str = "flood", **changes: Any) -> Ask:
    values = {
        "id": "flood-040012-20260510",
        "hazard": hazard,
        "event_at": EVENT,
        "bounds": BOUNDS,
        "max_units": 100,
    }
    return Ask.model_validate(values | changes)


def tiff(data: npt.NDArray[Any]) -> bytes:
    with MemoryFile() as memory:
        with memory.open(
            driver="GTiff",
            width=data.shape[2],
            height=data.shape[1],
            count=data.shape[0],
            dtype="uint16",
        ) as out:
            out.write(data.astype(np.uint16))
        return bytes(memory.read())


def scene(days: float, collection: str = SENTINEL_1_GRD, orbit: int = 95) -> Scene:
    ring = [[11.0, 43.5], [13.0, 43.5], [13.0, 45.0], [11.0, 45.0], [11.0, 43.5]]
    when = EVENT + timedelta(days=days)
    return Scene(
        id=f"{collection}-{when:%Y%m%d}",
        collection=collection,
        platform="sentinel-1a" if collection == SENTINEL_1_GRD else "sentinel-2b",
        time=when,
        geometry={"type": "Polygon", "coordinates": [ring]},
        relative_orbit=orbit,
    )


class Hub:
    """Il Process API finto: tutto si vede, salvo quello che un test copre di nubi."""

    def __init__(self, cloudy_days: tuple[str, ...] = ()) -> None:
        self.cloudy_days, self.bodies = cloudy_days, []  # type: ignore[var-annotated]
        self.radar_seen = True

    async def process(self, request: dict[str, Any], *, pu: float = 0.0) -> bytes:
        self.bodies.append(request)
        out = request["output"]
        shape = (out["height"], out["width"])
        source = request["input"]["data"][0]
        if source["type"] == "dem":
            return tiff(np.full((1, *shape), 1030))
        if source["type"] == "sentinel-1-grd":
            return tiff(np.full((2, *shape), 4500 if self.radar_seen else 0))
        day = source["dataFilter"]["timeRange"]["from"][:10]
        scl = np.full(shape, 9 if day in self.cloudy_days else 4)
        if out["width"] < 256:
            return tiff(np.stack([scl, np.ones(shape)]))
        bands = np.full((len(imagery.S2_BANDS), *shape), 1000)
        return tiff(np.concatenate([bands, scl[None], np.ones((1, *shape))]))


def analysis(
    scenes: list[Scene], hub: Hub, hazard: str = "flood", marked: int = 100, **changes: Any
) -> Analysis:
    async def catalogue(collection: str, start: datetime, end: datetime) -> list[Scene]:
        return [s for s in scenes if s.collection == collection and start <= s.time <= end]

    def predict() -> Any:
        def run(x: dict[str, npt.NDArray[np.float32]]) -> npt.NDArray[np.bool_]:
            found = np.zeros((256, 256), bool)
            found.ravel()[:marked] = True
            return found

        return run

    values: dict[str, Any] = {
        "ask": ask(hazard),
        "cfg": config.load(),
        "hub": hub,
        "catalogue": catalogue,
        "predict": predict,
        "water": lambda g: np.zeros((g.height, g.width), bool),
        "now": NOW,
    }
    return Analysis(**(values | changes))


@pytest.fixture
def hub() -> Hub:
    return Hub()
