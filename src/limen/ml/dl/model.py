"""1D-CNN over a 168-hour rainfall window (ITALICA-informed, V2.2).

The network and its window length are `limen_ml.rainfall_cnn`: a handful
of conv layers and a sigmoid head, tens of KB once exported to ONNX.
PyTorch is imported lazily, by :func:`build_rainfall_cnn`.
"""

from __future__ import annotations

from limen_ml.rainfall_cnn import SEQUENCE_LENGTH_HOURS, build_rainfall_cnn

__all__ = ["SEQUENCE_LENGTH_HOURS", "build_rainfall_cnn"]
