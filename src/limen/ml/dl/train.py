"""Offline DL training + ONNX export (V2.2).

Inputs: per-event rainfall windows (length :data:`SEQUENCE_LENGTH_HOURS`,
ending at the event time) labelled 1/0. Walk the IFFI inventory + a
balanced background sample exactly like :mod:`limen.ml.feature_store`,
but pull the *time series* rather than the static features.

Output: ``rainfall_cnn.onnx`` written to disk (configurable path). The
training loop and the export are `limen_ml.rainfall_cnn.train_rainfall_cnn`;
this adapter keeps Limen's degradation: without PyTorch, or with windows of
the wrong length, it logs and returns an empty result instead of raising.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import structlog
from limen_ml import rainfall_cnn
from limen_ml.rainfall_cnn import TrainedCNN

from limen.core.logging import get_logger
from limen.ml.dl.model import SEQUENCE_LENGTH_HOURS

_log: structlog.stdlib.BoundLogger = get_logger(__name__)

#: The result of one training run: ONNX path, epochs, final loss.
DLTrainResult = TrainedCNN


def train_rainfall_cnn(
    *,
    sequences: Any,
    labels: Any,
    epochs: int = 12,
    batch_size: int = 64,
    learning_rate: float = 1e-3,
    onnx_path: Path | None = None,
) -> DLTrainResult:
    """Train the small 1D-CNN and (optionally) export to ONNX.

    Accepts numpy arrays (``sequences`` shape ``[N, T]``, ``labels``
    shape ``[N]``) so callers don't need to materialise torch tensors
    themselves.
    """
    try:
        import numpy as np
        import torch  # noqa: F401
    except ImportError as exc:
        _log.warning("dl.train.skip", error=str(exc), hint="install the `dl` group")
        return DLTrainResult(onnx_path=None, epochs=0, final_loss=0.0)

    seq = np.asarray(sequences, dtype=float)
    if len(seq) == 0 or seq.ndim != 2 or seq.shape[1] != SEQUENCE_LENGTH_HOURS:
        _log.warning(
            "dl.train.bad_input",
            n=len(seq),
            expected_length=SEQUENCE_LENGTH_HOURS,
        )
        return DLTrainResult(onnx_path=None, epochs=0, final_loss=0.0)

    result = rainfall_cnn.train_rainfall_cnn(
        seq,
        labels,
        epochs=epochs,
        batch_size=batch_size,
        learning_rate=learning_rate,
        onnx_path=onnx_path,
    )
    if result.onnx_path is not None:
        _log.info("dl.export.done", path=str(result.onnx_path))
    return result


__all__ = ["DLTrainResult", "train_rainfall_cnn"]
