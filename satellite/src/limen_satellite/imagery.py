"""Le immagini Copernicus preparate come quelle su cui i modelli sono stati misurati.

ImpactMesh usa, a 10 m e nella proiezione UTM del posto, Sentinel-2 L2A (12 bande, numeri
interi con lo scarto del 2022 già tolto), Sentinel-1 corretto per il terreno in decibel e il
modello del terreno a 30 m. Le funzioni di questo modulo chiedono le stesse cose al Process API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import numpy as np
import numpy.typing as npt
from copernicus_ems.sentinelhub import estimate_pu, pass_window
from rasterio.io import MemoryFile

Floats = npt.NDArray[np.float32]
Mask = npt.NDArray[np.bool_]

RESOLUTION_M = 10
#: Il lato più lungo che il Process API accetta in una richiesta.
MAX_PIXELS = 2500
S2_BANDS = ("B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B11", "B12")
#: Catalogo e archivio danno allo stesso passaggio orari diversi: con 10 minuti alcune immagini
#: tornavano vuote. L'orbita dopo è a circa 100 minuti.
WINDOW_MINUTES = 45
#: I decibel viaggiano come interi a 16 bit, che costano la metà dei decimali: (dB + 60) · 100.
_DB_OFFSET, _DB_SCALE = 60.0, 100.0


@dataclass(frozen=True, slots=True)
class Grid:
    """Un rettangolo di pixel da 10 m in UTM; ``x0`` e ``y1`` sono l'angolo in alto a sinistra."""

    epsg: int
    x0: float
    y1: float
    width: int
    height: int

    @property
    def bbox(self) -> list[float]:
        return [
            self.x0,
            self.y1 - self.height * RESOLUTION_M,
            self.x0 + self.width * RESOLUTION_M,
            self.y1,
        ]

    @property
    def area_km2(self) -> float:
        return self.width * self.height * RESOLUTION_M**2 / 1e6


@dataclass(frozen=True, slots=True)
class Request:
    body: dict[str, Any]
    pu: float


def _request(
    grid: Grid,
    source: dict[str, Any],
    script: str,
    pu: float,
    when: datetime | None = None,
) -> Request:
    if max(grid.width, grid.height) > MAX_PIXELS:
        raise ValueError(f"at most {MAX_PIXELS} pixels a side")
    if when is not None:
        start, end = pass_window(when.astimezone(UTC), minutes=WINDOW_MINUTES)
        source = {
            **source,
            "dataFilter": {
                **source.get("dataFilter", {}),
                "timeRange": {
                    "from": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "to": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            },
        }
    return Request(
        body={
            "input": {
                "bounds": {
                    "bbox": grid.bbox,
                    "properties": {"crs": f"http://www.opengis.net/def/crs/EPSG/0/{grid.epsg}"},
                },
                "data": [source],
            },
            "output": {
                "width": grid.width,
                "height": grid.height,
                "responses": [{"identifier": "default", "format": {"type": "image/tiff"}}],
            },
            "evalscript": script,
        },
        pu=pu,
    )


def _script(bands: tuple[str, ...], outputs: int, value: str, units: str = "") -> str:
    names = ",".join(f'"{b}"' for b in bands)
    extra = f",units:{units}" if units else ""
    return (
        "//VERSION=3\n"
        f"function setup(){{return{{input:[{{bands:[{names}]{extra}}}],"
        f'output:{{bands:{outputs},sampleType:"UINT16"}}}}}}\n'
        f"function evaluatePixel(s){{{value}}}\n"
    )


def optical_request(grid: Grid, when: datetime) -> Request:
    """Le 12 bande di Sentinel-2, la classe della scena e dove l'immagine esiste."""
    units = ",".join(['"DN"'] * (len(S2_BANDS) + 2))
    values = ",".join(f"s.{b}" for b in S2_BANDS)
    return _request(
        grid,
        {"type": "sentinel-2-l2a"},
        _script(
            (*S2_BANDS, "SCL", "dataMask"),
            len(S2_BANDS) + 2,
            f"return[{values},s.SCL,s.dataMask]",
            f"[{units}]",
        ),
        estimate_pu(
            grid.width, grid.height, bands=len(S2_BANDS) + 1, float32=False, orthorectify=False
        ),
        when,
    )


def radar_request(grid: Grid, when: datetime) -> Request:
    """VV e VH corretti per il terreno, in decibel; 0 solo dove l'immagine non c'è.

    Copernicus toglie il rumore: sull'acqua ferma il segnale arriva a zero o sotto. È il buio
    più buio, non un dato mancante, e vale 1.
    """
    encode = (
        "const e=v=>v>0?Math.min(65535,Math.max(1,"
        f"Math.round((10*Math.log10(v)+{_DB_OFFSET})*{_DB_SCALE}))):1;"
        "return s.dataMask?[e(s.VV),e(s.VH)]:[0,0]"
    )
    return _request(
        grid,
        {
            "type": "sentinel-1-grd",
            "dataFilter": {"acquisitionMode": "IW", "polarization": "DV"},
            "processing": {
                "backCoeff": "GAMMA0_TERRAIN",
                "orthorectify": True,
                "demInstance": "COPERNICUS_30",
            },
        },
        _script(("VV", "VH", "dataMask"), 2, encode),
        estimate_pu(grid.width, grid.height, bands=2, float32=False, terrain_correction=True),
        when,
    )


def terrain_request(grid: Grid) -> Request:
    """La quota in metri, più 1000 perché l'intero senza segno non perda le depressioni."""
    return _request(
        grid,
        {
            "type": "dem",
            "dataFilter": {"demInstance": "COPERNICUS_30"},
            "processing": {"upsampling": "BILINEAR", "downsampling": "BILINEAR"},
        },
        _script(("DEM",), 1, "return[Math.round(s.DEM)+1000]"),
        estimate_pu(grid.width, grid.height, bands=1, float32=False, orthorectify=False),
    )


def cloud_request(grid: Grid, when: datetime, step: int) -> Request:
    """Classe della scena e copertura, un pixel ogni ``step``: costa poco e dice se si vede."""
    width, height = max(grid.width // step, 1), max(grid.height // step, 1)
    full = _request(
        grid,
        {"type": "sentinel-2-l2a"},
        _script(("SCL", "dataMask"), 2, "return[s.SCL,s.dataMask]"),
        estimate_pu(width, height, bands=1, float32=False, orthorectify=False),
        when,
    )
    full.body["output"] |= {"width": width, "height": height}
    return full


def clear(scene: npt.NDArray[Any], valid: Mask) -> Mask:
    """Dove il suolo si vede. L'ombra delle nubi (3) resta: il bruciato le somiglia."""
    return np.asarray(valid & ~np.isin(scene, (8, 9, 10)))


def read_clouds(tiff: bytes) -> tuple[npt.NDArray[np.uint16], Mask]:
    raw = _read(tiff, 2)
    return raw[0], raw[1] > 0


def _read(tiff: bytes, bands: int) -> npt.NDArray[np.uint16]:
    with MemoryFile(tiff) as memory, memory.open() as src:
        if src.count != bands:
            raise ValueError(f"{src.count} bands instead of {bands}")
        out: npt.NDArray[np.uint16] = src.read()
    return out


def read_optical(tiff: bytes) -> tuple[Floats, npt.NDArray[np.uint8], Mask]:
    """``(bande, classe della scena, dove c'è dato)``."""
    raw = _read(tiff, len(S2_BANDS) + 2)
    return raw[:-2].astype(np.float32), raw[-2].astype(np.uint8), raw[-1] > 0


def read_radar(tiff: bytes, floor: tuple[float, float]) -> tuple[Floats, Mask]:
    """``(VV e VH in decibel, dove c'è dato)``; senza dato 0, come nel codice dei pesi.

    ``floor`` è il valore più scuro che i modelli hanno visto spesso, per VV e per VH: le
    immagini dell'addestramento non scendono allo zero che il rumore tolto lascia qui.
    """
    raw = _read(tiff, 2)
    seen = (raw > 0).all(axis=0)
    lowest = np.array(floor, np.float32)[:, None, None]
    db = np.maximum(raw.astype(np.float32) / _DB_SCALE - _DB_OFFSET, lowest)
    return np.where(seen, db, np.float32(0)).astype(np.float32), seen


def read_terrain(tiff: bytes) -> Floats:
    return np.asarray(_read(tiff, 1)[0].astype(np.float32) - 1000, np.float32)
