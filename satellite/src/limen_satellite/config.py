"""La configurazione del servizio: ``config.yaml`` più le poche cartelle dall'ambiente."""

from __future__ import annotations

import os
from datetime import date
from functools import lru_cache
from importlib.resources import files
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Limits(_Strict):
    area_km2: float = Field(gt=0)
    side_px: int = Field(gt=0, le=2500)
    minutes: float = Field(gt=0)
    units: float = Field(gt=0)


class Search(_Strict):
    from_date: date
    after_days: int = Field(gt=0)
    before_days: int = Field(gt=0)
    month_days: int = Field(gt=0)
    month_gap_days: int = Field(gt=0)
    coverage_min: float = Field(gt=0, le=1)


class Clouds(_Strict):
    max_share: float = Field(ge=0, le=1)
    probes: int = Field(gt=0)
    step_px: int = Field(gt=0)


class Config(_Strict):
    limits: Limits
    search: Search
    clouds: Clouds
    visible_min: float = Field(gt=0, le=1)
    attempts: int = Field(gt=0)
    threads: int = Field(gt=0)


@lru_cache
def load() -> Config:
    text = files("limen_satellite").joinpath("config.yaml").read_text(encoding="utf-8")
    return Config.model_validate(yaml.safe_load(text))


def weights_dir() -> Path:
    return Path(os.environ.get("SATELLITE_WEIGHTS_DIR", "/weights"))


def runs_dir() -> Path:
    return Path(os.environ.get("SATELLITE_RUNS_DIR", "/runs"))
