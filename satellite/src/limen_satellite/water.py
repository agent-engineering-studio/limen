"""L'acqua che c'è sempre: fiumi, laghi e mare non sono allagamenti.

Mappa JRC Global Surface Water 1984-2021, stagionalità: i mesi dell'anno con acqua, 12 =
permanente. Dato libero della Commissione europea, distribuito da questo archivio.
"""

from __future__ import annotations

import math

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

from limen_satellite.imagery import RESOLUTION_M, Grid, Mask

URL = (
    "https://storage.googleapis.com/global-surface-water/downloads2021/seasonality/"
    "seasonality_{lon}_{lat}v1_4_2021.tif"
)
ALL_YEAR = 12
_NO_DATA = 255


class WaterMapError(RuntimeError):
    """La mappa non si legge: senza, un fiume passerebbe per un allagamento."""


def tile_names(grid: Grid) -> list[str]:
    """Le tessere di 10 gradi che toccano l'area, dal loro angolo in alto a sinistra."""
    west, south, east, north = transform_bounds(f"EPSG:{grid.epsg}", "EPSG:4326", *grid.bbox)
    lons = range(math.floor(west / 10) * 10, math.floor(east / 10) * 10 + 1, 10)
    lats = range(math.ceil(south / 10) * 10, math.ceil(north / 10) * 10 + 1, 10)
    return [
        URL.format(lon=f"{abs(x)}{'E' if x >= 0 else 'W'}", lat=f"{abs(y)}{'N' if y >= 0 else 'S'}")
        for x in lons
        for y in lats
    ]


def permanent(grid: Grid) -> Mask:
    """Dove l'acqua c'è tutto l'anno; un pixel fuori da ogni tessera è un errore, non asciutto."""
    months = np.full((grid.height, grid.width), _NO_DATA, np.uint8)
    place = from_origin(grid.x0, grid.y1, RESOLUTION_M, RESOLUTION_M)
    try:
        with rasterio.Env(
            GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
            CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
            GDAL_HTTP_TIMEOUT="60",
            GDAL_HTTP_MAX_RETRY="2",
        ):
            for url in tile_names(grid):
                with (
                    rasterio.open(url) as src,
                    WarpedVRT(
                        src,
                        crs=f"EPSG:{grid.epsg}",
                        transform=place,
                        width=grid.width,
                        height=grid.height,
                        src_nodata=_NO_DATA,
                        nodata=_NO_DATA,
                    ) as view,
                ):
                    part = view.read(1)
                months = np.where(part != _NO_DATA, part, months)
    except (rasterio.errors.RasterioError, OSError) as exc:
        raise WaterMapError(str(exc)) from exc
    if (months == _NO_DATA).any():
        raise WaterMapError("the map does not cover the whole area")
    return np.asarray(months == ALL_YEAR)
