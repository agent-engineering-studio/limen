"""ONNX-runtime wrapper used by the V2 ML engine for the M component.

The scorer is `limen_ml.rainfall_cnn.RainfallProbability`: without
`onnxruntime` (in the `ml` group), without the model file, or on a failed
prediction it answers the neutral 0.5, so the workflow never crashes. The
engine handles missing rainfall by passing a zero-padded window of
:data:`SEQUENCE_LENGTH_HOURS`.
"""

from __future__ import annotations

from collections.abc import Sequence

from limen_ml.rainfall_cnn import RainfallProbability, pad_or_trim

from limen.ml.dl.model import SEQUENCE_LENGTH_HOURS


class DLMeteoProbability(RainfallProbability):
    """Load an ONNX rainfall model + ``predict(window) → probability``.

    A *neutral* probability of 0.5 is returned when the ONNX session
    can't be initialised — the rest of the engine treats this as "no
    signal", which is the desired conservative degradation.
    """


def _pad_or_trim(values: Sequence[float], *, length: int = SEQUENCE_LENGTH_HOURS) -> list[float]:
    """`limen_ml.rainfall_cnn.pad_or_trim`: the last ``length`` values, zero-padded in front."""
    return pad_or_trim(values, length=length)


__all__ = ["DLMeteoProbability"]
