"""Honest metrics for the training pipeline + the promotion gate.

* :func:`auc_pr`, :func:`threshold_sweep`, :func:`conformal_quantiles` —
  from `limen_ml.metrics`: area under the precision-recall curve (the §2.6
  primary objective), operating points at fixed recall, split-conformal
  error bands.
* :func:`brier_score` — squared error on the calibrated probability.
  Sanity-checks calibration.
* :func:`hit_rate_far` — operational §2.5 metrics at a fixed threshold.
* :func:`mean_lead_time_hours` — operational §2.5 lead time given
  per-sample valuation times and event times.

numpy is a dependency of limen-ml; scikit-learn is imported only by
:func:`auc_pr`.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from limen_core import verification
from limen_ml.metrics import auc_pr, conformal_quantiles, threshold_sweep


def brier_score(y_true: Any, y_prob: Any) -> float:
    """``limen_core.verification.brier``; 0.0 senza campioni."""
    import numpy as np

    valore = verification.brier(
        np.asarray(y_true, dtype=bool).tolist(), np.asarray(y_prob, dtype=float).tolist()
    )
    return 0.0 if valore is None else float(valore)


def _contingency(y_true: Any, y_prob: Any, threshold: float) -> verification.Contingency:
    import numpy as np

    return verification.Contingency.at(
        np.asarray(y_true, dtype=int).astype(bool).tolist(),
        np.asarray(y_prob, dtype=float).tolist(),
        threshold=threshold,
    )


def hit_rate_far(y_true: Any, y_prob: Any, *, threshold: float) -> tuple[float, float]:
    """Operational hit-rate + false-alarm ratio at the given probability cutoff.

    ``limen_core.verification.Contingency``; an empty denominator reads 0.0.
    """
    c = _contingency(y_true, y_prob, threshold)
    return float(c.hit_rate or 0.0), float(c.false_alarm_ratio or 0.0)


def mean_lead_time_hours(
    valuation_times: Sequence[datetime],
    event_times: Sequence[datetime],
    *,
    hits: Sequence[bool],
) -> float:
    """Mean (event - valuation) for hit samples, in hours; 0.0 with none."""
    valore = verification.mean_lead_hours(valuation_times, event_times, hits=hits)
    return 0.0 if valore is None else valore


def tss(y_true: Any, y_prob: Any, *, threshold: float) -> tuple[float, float, float]:
    """(TSS, sensitivity, specificity) at a probability cutoff.

    TSS = sensitivity + specificity - 1 — the skill score landslide
    literature prefers because, unlike accuracy, it is insensitive to
    the negative/positive imbalance of the dataset. An empty denominator
    reads 0.0.
    """
    c = _contingency(y_true, y_prob, threshold)
    sens = float(c.hit_rate or 0.0)
    spec = float(c.specificity or 0.0)
    return sens + spec - 1.0, sens, spec


__all__ = [
    "auc_pr",
    "brier_score",
    "conformal_quantiles",
    "hit_rate_far",
    "mean_lead_time_hours",
    "threshold_sweep",
    "tss",
]
