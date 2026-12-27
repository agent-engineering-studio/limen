"""Che cosa si chiede al servizio e che cosa risponde: tre esiti soli, mai uno zero muto."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from limen_satellite.model import Hazard

RUN_ID = re.compile(r"^[a-z0-9-]{8,80}$")
Outcome = Literal["observed", "not_observed", "not_run"]
Reason = Literal[
    # non osservato
    "not_yet",
    "no_pass",
    "cloudy",
    "no_permanent_water_map",
    # non eseguito
    "interrupted",
    "timeout",
    "no_credentials",
    "weights",
    "units",
    "source_unavailable",
    "failed",
]

CREDIT = "Contains modified Copernicus Sentinel data {years}"
WATER_CREDIT = "Permanent water: EC JRC/Google, Global Surface Water 1984-2021"
CAUTION_EMPTY = (
    "Small floods and burnt areas often escape the model: an empty map does not prove that "
    "nothing happened."
)
CAUTION = (
    "Measured on past events worldwide, not on Italy alone. It is an estimate from satellite "
    "images, not an official map and not a warning."
)


class Ask(BaseModel):
    """Un'analisi: un rettangolo in gradi, un pericolo, l'ora dell'evento."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: Annotated[str, Field(pattern=RUN_ID.pattern)]
    hazard: Hazard
    event_at: AwareDatetime
    bounds: tuple[float, float, float, float]
    max_units: float = Field(gt=0)

    @model_validator(mode="after")
    def _box(self) -> Self:
        west, south, east, north = self.bounds
        if not (-180 <= west < east <= 180 and -80 <= south < north <= 84):
            raise ValueError("bounds must be west, south, east, north in degrees")
        return self


class Image(BaseModel):
    kind: Literal["radar", "optical"]
    moment: Literal["month_before", "before", "after"]
    satellite: str
    acquired_at: datetime
    hours_from_event: float


class Result(BaseModel):
    id: str
    hazard: Hazard
    event_at: datetime
    outcome: Outcome
    reason: Reason | None = None
    event_km2: float | None = None
    area_km2: float | None = None
    visible_pct: float | None = None
    images: list[Image] = []
    model: str
    revision: str
    credit: str | None = None
    caution: str | None = None
    units: float | None = None  # None: interrotta, non si sa quanto ha speso
    seconds: float = 0.0

    @model_validator(mode="after")
    def _honest(self) -> Self:
        if (self.outcome == "observed") != (self.event_km2 is not None):
            raise ValueError("an area is given only when it was observed")
        if (self.outcome == "observed") == (self.reason is not None):
            raise ValueError("every other outcome says why")
        return self
