"""Le librerie del modello si caricano insieme: gli altri test non toccano mai torch."""

from __future__ import annotations


def test_the_model_library_loads() -> None:
    import torch
    from terratorch.tasks import SemanticSegmentationTask
    from torchvision.ops import nms

    boxes = torch.tensor([[0.0, 0.0, 1.0, 1.0], [0.0, 0.0, 1.0, 1.0]])
    assert nms(boxes, torch.tensor([0.9, 0.8]), 0.5).tolist() == [0]
    assert SemanticSegmentationTask is not None
