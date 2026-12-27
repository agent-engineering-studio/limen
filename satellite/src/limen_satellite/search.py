"""Quali passaggi usare per le tre date che i modelli leggono."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from copernicus_ems.scenes import Scene
from rasterio.warp import transform_bounds
from shapely.geometry import box, shape
from shapely.ops import unary_union

from limen_satellite.config import Config
from limen_satellite.imagery import RESOLUTION_M, Grid
from limen_satellite.model import TILE

Bounds = tuple[float, float, float, float]


class AreaError(ValueError):
    """L'area è troppo grande per una sola analisi."""


@dataclass(frozen=True, slots=True)
class Pass:
    satellite: str
    time: datetime
    orbit: int | None


def grid_for(bounds: Bounds, cfg: Config) -> Grid:
    """Il rettangolo in UTM, allargato a tessere intere del modello."""
    west, south, east, north = bounds
    lon, lat = (west + east) / 2, (south + north) / 2
    epsg = (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1
    x0, y0, x1, y1 = transform_bounds("EPSG:4326", f"EPSG:{epsg}", *bounds)
    area = (x1 - x0) * (y1 - y0) / 1e6
    if area > cfg.limits.area_km2:
        raise AreaError(f"{area:.0f} km² asked, at most {cfg.limits.area_km2:.0f}")
    step = TILE * RESOLUTION_M
    columns, rows = math.ceil((x1 - x0) / step), math.ceil((y1 - y0) / step)
    if max(columns, rows) * TILE > cfg.limits.side_px:
        longest = cfg.limits.side_px // TILE * step / 1000
        raise AreaError(f"the area is longer than {longest:.0f} km on one side")

    def start(low: float, high: float, tiles: int) -> float:
        middle = (low + high) / 2 - tiles * step / 2
        return round(middle / RESOLUTION_M) * RESOLUTION_M

    return Grid(
        epsg, start(x0, x1, columns), start(y0, y1, rows) + rows * step, columns * TILE, rows * TILE
    )


def group(scenes: Sequence[Scene], bounds: Bounds, coverage_min: float) -> list[Pass]:
    """I passaggi che coprono l'area, in ordine di tempo; le scene di uno stesso giro insieme."""
    groups: dict[str, dict[str, Scene]] = {}
    for s in scenes:
        groups.setdefault(s.datatake_id or s.id, {})[s.id] = s
    frame, out = box(*bounds), []
    for members in groups.values():
        ordered = sorted(members.values(), key=lambda s: s.time)
        seen = unary_union([shape(s.geometry).buffer(0) for s in ordered])
        if seen.intersection(frame).area / frame.area >= coverage_min:
            first = ordered[0]
            out.append(Pass(first.platform, first.time, first.relative_orbit))
    return sorted(out, key=lambda p: p.time)


def after(passes: Sequence[Pass], event: datetime) -> list[Pass]:
    return [p for p in passes if p.time >= event]


def before(passes: Sequence[Pass], event: datetime) -> list[Pass]:
    return [p for p in reversed(passes) if p.time < event]


def month_before(passes: Sequence[Pass], reference: Pass, cfg: Config) -> list[Pass]:
    """I passaggi circa un mese prima di ``reference``, dal più vicino a quella data."""
    target = reference.time - timedelta(days=cfg.search.month_days)
    latest = reference.time - timedelta(days=cfg.search.month_gap_days)
    return sorted((p for p in passes if p.time <= latest), key=lambda p: abs(p.time - target))


def radar_dates(
    passes: Sequence[Pass], event: datetime, cfg: Config
) -> tuple[Pass, Pass, Pass] | None:
    """Mese prima, prima, dopo: dalla stessa orbita, o cambierebbero le ombre e non il suolo."""
    for late in after(passes, event):
        same = [p for p in passes if p.orbit is not None and p.orbit == late.orbit]
        if early := before(same, event):
            older = month_before(same, early[0], cfg)
            return (older[0] if older else early[0]), early[0], late
    return None
