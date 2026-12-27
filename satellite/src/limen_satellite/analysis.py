"""Un'analisi dall'inizio alla fine: immagini, modello, un esito dei tre.

Gira in un processo suo (:mod:`limen_satellite.job`), così il servizio lo può fermare se passa
il tempo e la memoria torna libera quando finisce.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

import httpx
import numpy as np
from copernicus_ems.errors import EmsError
from copernicus_ems.scenes import SENTINEL_1_GRD, SENTINEL_2_L2A, Scene

from limen_satellite import imagery, model, search
from limen_satellite.config import Config
from limen_satellite.contract import (
    CAUTION,
    CAUTION_EMPTY,
    CREDIT,
    WATER_CREDIT,
    Ask,
    Image,
    Reason,
    Result,
)
from limen_satellite.water import WaterMapError

MOMENTS: tuple[Literal["month_before", "before", "after"], ...] = (
    "month_before",
    "before",
    "after",
)


class NotObservedError(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


class UnitsError(Exception):
    """L'analisi costerebbe più di quanto le è stato concesso."""


class Hub(Protocol):
    async def process(self, request: dict[str, object], *, pu: float = 0.0) -> bytes: ...


class Catalogue(Protocol):
    async def __call__(self, collection: str, start: datetime, end: datetime) -> list[Scene]: ...


def check(ask: Ask, now: datetime, cfg: Config) -> imagery.Grid:
    """Rifiuta prima di spendere: area, ora dell'evento."""
    if ask.event_at > now:
        raise ValueError("the event is in the future")
    if ask.event_at.date() < cfg.search.from_date + timedelta(days=cfg.search.before_days):
        raise ValueError(f"the archive does not cover events before {cfg.search.from_date}")
    return search.grid_for(ask.bounds, cfg)


def max_cost(hazard: model.Hazard, grid: imagery.Grid, cfg: Config) -> float:
    """Le unità nel caso peggiore, tutte le prove delle nubi e un tentativo ripetuto compresi."""
    any_day = datetime(2020, 1, 1, tzinfo=UTC)
    radar = imagery.radar_request(grid, any_day).pu
    total, largest = 3 * radar + imagery.terrain_request(grid).pu, radar
    if model.WEIGHTS[hazard].optical:
        optical = imagery.optical_request(grid, any_day).pu
        probe = imagery.cloud_request(grid, any_day, cfg.clouds.step_px).pu
        total += 3 * (optical + cfg.clouds.probes * probe)
        largest = max(largest, optical)
    # Per eccesso: arrotondata in giù, la prenotazione fermerebbe l'ultima richiesta.
    return math.ceil(10 * (total + (cfg.attempts - 1) * largest)) / 10


@dataclass(slots=True)
class Analysis:
    ask: Ask
    cfg: Config
    hub: Hub
    catalogue: Catalogue
    predict: Callable[[], model.Predict]
    water: Callable[[imagery.Grid], imagery.Mask]
    now: datetime
    units: float = field(default=0.0)

    async def run(self) -> Result:
        grid = check(self.ask, self.now, self.cfg)
        try:
            return await self._observe(grid)
        except NotObservedError as exc:
            return self._result(grid, outcome="not_observed", reason=exc.reason)

    async def _observe(self, grid: imagery.Grid) -> Result:
        optical = model.WEIGHTS[self.ask.hazard].optical
        # Prima l'ottica: sotto le nubi si smette senza pagare il radar.
        s2_dates = await self._optical_dates(grid) if optical else None
        s1_dates = search.radar_dates(
            await self._passes(SENTINEL_1_GRD), self.ask.event_at, self.cfg
        )
        if s1_dates is None:
            raise NotObservedError(self._absent())
        permanent = self._water(grid) if self.ask.hazard == "flood" else None

        dem = imagery.read_terrain(await self._get(imagery.terrain_request(grid)))
        floor = model.WEIGHTS[self.ask.hazard].radar_floor
        radar, seen = [], np.ones((grid.height, grid.width), bool)
        for p in s1_dates:
            db, ok = imagery.read_radar(await self._get(imagery.radar_request(grid, p.time)), floor)
            radar.append(db)
            seen &= ok
        # Le nubi si contano dopo: un radar che non copre l'area non è «nuvoloso».
        if seen.mean() < self.cfg.visible_min:
            raise NotObservedError(self._absent())
        bands = []
        for i, p in enumerate(s2_dates or ()):
            values, scene, ok = imagery.read_optical(
                await self._get(imagery.optical_request(grid, p.time))
            )
            bands.append(values)
            if MOMENTS[i] != "month_before":
                seen &= imagery.clear(scene, ok)
        if seen.mean() < self.cfg.visible_min:
            raise NotObservedError("cloudy")

        found = self._mark(grid, bands or None, radar, dem) & seen
        if permanent is not None:
            found &= ~permanent
        images = self._images("radar", s1_dates)
        if s2_dates is not None:
            images += self._images("optical", s2_dates)
        km2 = round(float(found.sum()) * imagery.RESOLUTION_M**2 / 1e6, 2)
        years = sorted({i.acquired_at.year for i in images})
        credit = CREDIT.format(years=", ".join(map(str, years)))
        return self._result(
            grid,
            outcome="observed",
            event_km2=km2,
            visible_pct=round(100 * float(seen.mean()), 1),
            images=images,
            credit=credit if permanent is None else f"{credit}. {WATER_CREDIT}",
            caution=CAUTION if km2 > 0 else f"{CAUTION_EMPTY} {CAUTION}",
        )

    def _mark(
        self,
        grid: imagery.Grid,
        s2: list[imagery.Floats] | None,
        s1: list[imagery.Floats],
        dem: imagery.Floats,
    ) -> imagery.Mask:
        """Il modello, una tessera alla volta; l'immagine dell'evento vale anche per il «dopo»."""
        run, out = self.predict(), np.zeros(dem.shape, bool)
        size, order = model.TILE, (0, 1, 2, 2)
        for y in range(0, grid.height, size):
            for x in range(0, grid.width, size):
                cut = (slice(y, y + size), slice(x, x + size))
                part = None if s2 is None else np.stack([s2[i][:, *cut] for i in order])
                radar = np.stack([s1[i][:, *cut] for i in order])
                out[cut] = run(model.inputs(self.ask.hazard, part, radar, dem[cut]))
        return out

    def _water(self, grid: imagery.Grid) -> imagery.Mask:
        try:
            return self.water(grid)
        except WaterMapError as exc:
            raise NotObservedError("no_permanent_water_map") from exc

    async def _passes(self, collection: str) -> list[search.Pass]:
        s = self.cfg.search
        start = self.ask.event_at - timedelta(days=s.before_days)
        end = min(self.ask.event_at + timedelta(days=s.after_days), self.now)
        scenes = await self.catalogue(collection, start, end)
        return search.group(scenes, self.ask.bounds, s.coverage_min)

    async def _optical_dates(
        self, grid: imagery.Grid
    ) -> tuple[search.Pass, search.Pass, search.Pass]:
        passes = await self._passes(SENTINEL_2_L2A)
        late = search.after(passes, self.ask.event_at)
        if not late:
            raise NotObservedError(self._absent())
        event = await self._clear_pass(grid, late, self.cfg.visible_min)
        if event is None:
            raise NotObservedError("cloudy")
        early = await self._clear_pass(
            grid, search.before(passes, self.ask.event_at), self.cfg.visible_min
        )
        if early is None:
            raise NotObservedError("cloudy")
        older = await self._clear_pass(
            grid, search.month_before(passes, early, self.cfg), self.cfg.visible_min
        )
        return older or early, early, event

    async def _clear_pass(
        self, grid: imagery.Grid, passes: list[search.Pass], least: float
    ) -> search.Pass | None:
        """Il primo con poche nubi sull'area; se non c'è, il più limpido sopra ``least``."""
        best: tuple[float, search.Pass] | None = None
        for p in passes[: self.cfg.clouds.probes]:
            probe = imagery.cloud_request(grid, p.time, self.cfg.clouds.step_px)
            share = float(imagery.clear(*imagery.read_clouds(await self._get(probe))).mean())
            if share >= 1 - self.cfg.clouds.max_share:
                return p
            if share >= least and (best is None or share > best[0]):
                best = (share, p)
        return best[1] if best else None

    async def _get(self, request: imagery.Request) -> bytes:
        """Una richiesta: ogni tentativo si conta, perché una risposta persa può essere costata."""
        for attempt in range(self.cfg.attempts):
            allowed = min(self.ask.max_units, self.cfg.limits.units)
            if self.units + request.pu > allowed:
                raise UnitsError(f"more than {allowed:.0f} units")
            self.units += request.pu
            try:
                return await self.hub.process(request.body, pu=request.pu)
            except (EmsError, httpx.HTTPError):
                if attempt == self.cfg.attempts - 1:
                    raise
        raise AssertionError("attempts >= 1")

    def _absent(self) -> Reason:
        waiting = self.now < self.ask.event_at + timedelta(days=self.cfg.search.after_days)
        return "not_yet" if waiting else "no_pass"

    def _images(
        self, kind: Literal["radar", "optical"], passes: tuple[search.Pass, ...]
    ) -> list[Image]:
        return [
            Image(
                kind=kind,
                moment=moment,
                satellite=p.satellite,
                acquired_at=p.time,
                hours_from_event=round((p.time - self.ask.event_at).total_seconds() / 3600, 1),
            )
            for moment, p in zip(MOMENTS, passes, strict=True)
        ]

    def _result(self, grid: imagery.Grid, **values: object) -> Result:
        w = model.WEIGHTS[self.ask.hazard]
        return Result.model_validate(
            {
                "id": self.ask.id,
                "hazard": self.ask.hazard,
                "event_at": self.ask.event_at,
                "area_km2": round(grid.area_km2, 1),
                "model": w.name,
                "revision": w.revision,
                "units": round(self.units, 1),
                **values,
            }
        )
