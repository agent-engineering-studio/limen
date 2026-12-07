"""Pydantic DTOs for Open-Meteo responses.

The DTOs are intentionally close to the API's hourly schema: parsing
stays simple, and downstream code (the scoring engine in Phase 3) can do
its own aggregation.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class WeatherSample(BaseModel):
    """One hourly observation at a meteo-cell centroid."""

    model_config = {"frozen": True}

    timestamp: datetime
    # ``None`` = ora non misurata: la fonte ha risposto ``null`` (un'istanza
    # propria che non ha quell'ora del modello, la coda oltre l'orizzonte).
    # Non è un'ora asciutta: limen-core la tiene fuori dalla cumulata e dentro
    # l'evento come limite inferiore, e una finestra tutta ``None`` non chiude
    # il cancello d'innesco (#857).
    precipitation_mm: float | None = 0.0
    soil_moisture_0_7_cm: float | None = None
    soil_moisture_7_28_cm: float | None = None
    snowfall_cm: float | None = None
    snow_depth_m: float | None = None
    # Fire weather (#61). Optional like every other column: a snapshot cached
    # before these existed, or an archive window that lacks them, must still
    # parse -- the FWI step then reports no observation for that day.
    temperature_c: float | None = None
    relative_humidity_pct: float | None = None
    wind_speed_kmh: float | None = None

    @field_validator("precipitation_mm")
    @classmethod
    def _non_negative_precip(cls, v: float | None) -> float | None:
        return None if v is None else max(v, 0.0)

    @property
    def has_fire_weather(self) -> bool:
        return (
            self.temperature_c is not None
            and self.relative_humidity_pct is not None
            and self.wind_speed_kmh is not None
        )


class FireWeatherObservation(BaseModel):
    """The four daily inputs of the FWI chain, at local noon.

    Lives here rather than in the scoring package because it is a *reading*
    of the weather, not an interpretation of it: the pure FWI module takes
    these numbers and knows nothing about where they came from.
    """

    model_config = {"frozen": True}

    day: date
    temperature_c: float
    relative_humidity_pct: float = Field(..., ge=0.0, le=100.0)
    wind_speed_kmh: float = Field(..., ge=0.0)
    rain_24h_mm: float = Field(..., ge=0.0)


class MeteoSnapshot(BaseModel):
    """A timeseries window for a single meteo-cell centroid.

    Source data are at ~9 km spatial resolution; multiple risk cells (1 km²)
    share the same snapshot. The caller clusters by centroid to amortise.
    """

    centroid_lon: float
    centroid_lat: float
    window_start: datetime
    window_end: datetime
    samples: list[WeatherSample] = Field(default_factory=list)
    source: str = "open-meteo"
    api_version: str | None = None

    @property
    def total_precipitation_mm(self) -> float:
        """La pioggia misurata: le ore non misurate non aggiungono nulla (un minimo)."""
        return float(
            sum(s.precipitation_mm for s in self.samples if s.precipitation_mm is not None)
        )

    @property
    def max_soil_moisture_0_7_cm(self) -> float | None:
        values = [
            s.soil_moisture_0_7_cm for s in self.samples if s.soil_moisture_0_7_cm is not None
        ]
        return max(values) if values else None

    def noon_observation(self, day: date, *, noon_hour: int) -> FireWeatherObservation | None:
        """Fire weather at local noon on ``day``, with the rain of the 24 h before it.

        The FWI chain is defined on a single daily observation taken at local
        noon (Van Wagner 1987 §2), not on a daily mean: the codes model the
        moisture of fuels at the hottest, driest hour, and averaging would
        systematically understate the danger.

        Snapshots are requested in UTC; ``noon_hour`` is `fwi.ora_osservazione_utc`
        of `wildfire.yaml` (#289) — no default, so no caller can drift from
        the configured hour. Solar noon in Italy is 11 UTC.

        Returns ``None`` when the day has no sample carrying all three
        variables: a missing observation must not silently become a zero,
        which the recursive codes would then carry forward for days.
        """
        candidates = [s for s in self.samples if s.timestamp.date() == day and s.has_fire_weather]
        if not candidates:
            return None
        noon = min(candidates, key=lambda s: abs(s.timestamp.hour - noon_hour))
        window_start = noon.timestamp - timedelta(hours=24)
        # Le ore non misurate non sommano (come prima, quando valevano 0,0):
        # meno pioggia rende la catena più secca, cioè più allarmata, non meno.
        rain = sum(
            s.precipitation_mm
            for s in self.samples
            if window_start < s.timestamp <= noon.timestamp and s.precipitation_mm is not None
        )
        # mypy: `has_fire_weather` already proved these are not None.
        assert noon.temperature_c is not None
        assert noon.relative_humidity_pct is not None
        assert noon.wind_speed_kmh is not None
        return FireWeatherObservation(
            day=day,
            temperature_c=noon.temperature_c,
            relative_humidity_pct=min(max(noon.relative_humidity_pct, 0.0), 100.0),
            wind_speed_kmh=max(noon.wind_speed_kmh, 0.0),
            rain_24h_mm=float(rain),
        )


class ModelRain(BaseModel):
    """La pioggia di un modello su un punto, o perché manca (#859).

    ``mm`` è ``None`` quando il modello manca: ``reason`` dice se la serie
    era tutta vuota (``empty``: il modello non copre il punto, o l'istanza
    non ha corse recenti) o bucata (``gappy``: una somma con ore mancanti
    sembrerebbe meno pioggia) o se la corsa del modello è ferma (``stalled``:
    i valori ci sono, ma vengono da una corsa vecchia, e la forbice non li
    conta). ``valid_hours`` conta le ore con un valore.
    """

    model_config = {"frozen": True}

    model: str
    mm: float | None
    valid_hours: int
    reason: Literal["empty", "gappy", "stalled"] | None = None
