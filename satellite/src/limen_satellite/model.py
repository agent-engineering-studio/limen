"""I due modelli TerraMind pubblicati, usati come sono: nessun addestramento, nessuna soglia.

La normalizzazione viene dal codice uscito con i pesi (IBM/ImpactMesh d3855b71).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
import numpy.typing as npt

Floats = npt.NDArray[np.float32]
Mask = npt.NDArray[np.bool_]
Hazard = Literal["flood", "wildfire"]
Inputs = dict[str, Floats]
Predict = Callable[[Inputs], Mask]

TILE = 256
DATES = 4


@dataclass(frozen=True, slots=True)
class Weights:
    name: str
    revision: str
    file: str
    config: str
    sha256: str
    optical: bool
    #: Il 1° percentile di VV e VH, in decibel, sulle immagini della misura di eventi che i
    #: pesi conoscevano già: 266 tessere di alluvioni e 283 di incendi, una su otto.
    radar_floor: tuple[float, float]
    #: ``modalità -> (medie, deviazioni)`` per banda.
    stats: dict[str, tuple[tuple[float, ...], tuple[float, ...]]]


# fmt: off
WEIGHTS: dict[Hazard, Weights] = {
    "flood": Weights(
        name="ibm-esa-geospatial/TerraMind-base-Flood",
        revision="1e4b2429d17234922f8d92beb0d725af4db85c08",
        file="TerraMind_v1_base_ImpactMesh_flood.pt",
        config="terramind_v1_base_impactmesh_flood.yaml",
        sha256="22627584c2db618c2f6ddb64b411a95762a893becb25104e3f66bfebecaa71e9",
        optical=False,
        radar_floor=(-21.2, -26.1),
        stats={
            "S2L2A": (
                (1223.128, 1251.355, 1423.443, 1408.984, 1786.818, 2448.316,
                 2685.642, 2745.795, 2817.936, 3194.081, 1964.659, 1399.317),
                (2358.709, 2227.598, 2082.363, 2068.519, 2086.682, 2003.085,
                 2019.494, 2060.309, 2014.732, 2992.644, 1414.951, 1218.357),
            ),
            "S1RTC": ((-9.98, -15.968), (4.24, 4.105)),
            "DEM": ((141.786,), (189.363,)),
        },
    ),
    "wildfire": Weights(
        name="ibm-esa-geospatial/TerraMind-base-Fire",
        revision="6eb5178aac4f8a4191796258ae26e796195cc00d",
        file="TerraMind_v1_base_ImpactMesh_fire.pt",
        config="terramind_v1_base_impactmesh_fire.yaml",
        sha256="c16c070d95e9944c4b1a14c56cdd16f7821b133c8f2521985b579d08c2d8c72e",
        optical=True,
        radar_floor=(-20.2, -25.6),
        stats={
            "S2L2A": (
                (801.325, 861.655, 991.636, 1019.702, 1366.43, 2000.191,
                 2255.338, 2354.884, 2481.838, 2747.908, 2185.777, 1495.209),
                (1960.514, 1732.936, 1494.812, 1384.473, 1385.129, 1309.367,
                 1322.601, 1352.448, 1336.39, 2379.374, 1145.593, 991.566),
            ),
            "S1RTC": ((-9.838, -15.465), (3.505, 3.422)),
            "DEM": ((412.745,), (354.58,)),
        },
    ),
}
# fmt: on


class WeightsError(RuntimeError):
    """I pesi mancano o non sono quelli misurati."""


def check_weights(folder: Path, hazard: Hazard) -> Path:
    """Il file dei pesi, solo se la sua impronta è quella fissata."""
    w = WEIGHTS[hazard]
    path = folder / w.file
    if not path.is_file() or not (folder / w.config).is_file():
        raise WeightsError(f"weights missing for {hazard}")
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != w.sha256:
            raise WeightsError(f"weights for {hazard} do not match their fingerprint")
    return path


def inputs(hazard: Hazard, s2: Floats | None, s1: Floats, dem: Floats) -> Inputs:
    """``modalità -> (1, bande, date, h, w)`` normalizzate.

    ``s2`` (date, 12, h, w) e ``s1`` (date, 2, h, w) hanno le quattro date in ordine; ``dem``
    (h, w). Senza dato il valore grezzo è 0, come nell'addestramento.
    """
    raw = {
        "S2L2A": np.zeros((DATES, 12, *dem.shape), np.float32) if s2 is None else s2,
        "S1RTC": s1,
        "DEM": np.repeat(dem[None, None], DATES, axis=0),
    }
    out: Inputs = {}
    for name, x in raw.items():
        means, stds = WEIGHTS[hazard].stats[name]
        if x.shape != (DATES, len(means), *dem.shape):
            raise ValueError(f"{name}: unexpected shape {x.shape}")
        m, s = (np.array(v, np.float32)[None, :, None, None] for v in (means, stds))
        out[name] = ((np.nan_to_num(x) - m) / s).transpose(1, 0, 2, 3)[None].astype(np.float32)
    return out


def load(folder: Path, hazard: Hazard, threads: int = 6, device: str = "cpu") -> Predict:
    """Controlla i pesi, carica il modello e restituisce la funzione che marca l'evento."""
    path = check_weights(folder, hazard)
    import torch
    import yaml
    from terratorch.tasks import SemanticSegmentationTask

    config = yaml.safe_load((folder / WEIGHTS[hazard].config).read_text())
    args = config["model"]["init_args"]
    args["model_args"]["backbone_pretrained"] = False
    args.pop("tiled_inference_parameters", None)
    task = SemanticSegmentationTask(**args)
    saved = torch.load(path, map_location="cpu", weights_only=True)
    task.load_state_dict(saved.get("state_dict", saved), strict=True)
    net = task.model.eval().to(device)
    torch.set_num_threads(threads)

    def run(x: Inputs) -> Mask:
        with torch.inference_mode():
            out = net({k: torch.from_numpy(v).to(device) for k, v in x.items()}).output
        return np.asarray(out.argmax(dim=1)[0].cpu().numpy() == 1)

    return run
