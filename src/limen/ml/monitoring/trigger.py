"""Retraining trigger — combines drift signals with new-event arrivals.

Fires when EITHER:
* the configured PSI / KS / prediction-drift thresholds are breached, OR
* enough new IFFI events have landed since the last training run.

The decision is `limen_ml.drift.RetrainingTrigger`; this adapter keeps
Limen's keyword names (`new_iffi_since_last_train`). The trigger does NOT
auto-promote — it merely signals that a new training run should be
scheduled. Operators still apply the promotion gate from
:mod:`limen.ml.promozione` before the new model becomes champion.
"""

from __future__ import annotations

from dataclasses import dataclass

from limen_ml import drift as _drift

from limen.ml.monitoring.drift import DriftReport


@dataclass(frozen=True, slots=True)
class RetrainingTrigger:
    """Decision result for one monitoring tick."""

    should_retrain: bool
    reason: str

    @classmethod
    def from_inputs(
        cls,
        *,
        drift: DriftReport,
        new_iffi_since_last_train: int,
        new_iffi_threshold: int = 50,
    ) -> RetrainingTrigger:
        decisione = _drift.RetrainingTrigger.from_inputs(
            drift=drift,
            new_events_since_last_train=new_iffi_since_last_train,
            new_events_threshold=new_iffi_threshold,
        )
        return cls(decisione.should_retrain, decisione.reason)


__all__ = ["RetrainingTrigger"]
