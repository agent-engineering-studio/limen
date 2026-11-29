"""Drift detection primitives (project doc §3.15), from `limen_ml.drift`.

* :func:`population_stability_index` — feature drift between the
  training distribution and a recent live distribution, in deciles of
  the reference;
* :func:`ks_distance` — two-sample Kolmogorov-Smirnov statistic;
* :func:`prediction_drift` — absolute change in mean predicted
  probability between two windows.

:func:`make_report` checks them against the thresholds of
``settings.monitoring``; :func:`peggiore` is `limen_ml.drift.worst` under
Limen's name.
"""

from __future__ import annotations

from limen_ml.drift import (
    DriftReport,
    ks_distance,
    make_report,
    population_stability_index,
    prediction_drift,
)
from limen_ml.drift import worst as peggiore

__all__ = [
    "DriftReport",
    "ks_distance",
    "make_report",
    "peggiore",
    "population_stability_index",
    "prediction_drift",
]
