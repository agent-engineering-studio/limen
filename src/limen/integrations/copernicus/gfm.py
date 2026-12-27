"""Le mappe dell'acqua di Copernicus GFM dal catalogo aperto di EODC: niente chiavi, niente costo.

L'impronta di un prodotto nel catalogo è quella della **tessera**, non della scena:
se il satellite ha guardato l'area lo dicono solo i pixel. Chi chiama legge prima il
raster dell'allagato, che pesa poco, e gli altri due solo per il passaggio buono.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import numpy as np

from limen.core.satellite_images import CRS_MAPPA, AcquaVista, Riquadro
from limen.core.satellite_water import VUOTO, Scena
from limen.integrations._http import fetch_with_retry

if TYPE_CHECKING:
    from numpy.typing import NDArray

_RASTER = ("ensemble_flood_extent", "exclusion_mask", "reference_water_mask")


async def cerca(area: Riquadro, dal: datetime, al: datetime, cfg: AcquaVista) -> list[Scena]:
    """I prodotti GFM delle tessere che toccano l'area; solleva se la ricerca non è completa."""
    finestra = "/".join(t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") for t in (dal, al))
    corpo: dict[str, Any] | None = {
        "collections": [cfg.raccolta],
        "bbox": list(area.bounds),
        "datetime": finestra,
        "limit": cfg.per_pagina,
    }
    scene: list[Scena] = []
    for _ in range(cfg.pagine_max):
        pagina = (await fetch_with_retry("POST", cfg.catalogo, json=corpo)).json()
        scene += [_scena(i, cfg) for i in pagina["features"]]
        corpo = _seguito(pagina.get("links", ()))
        if corpo is None:
            return scene
    raise ValueError(f"il catalogo GFM ha più di {cfg.pagine_max} pagine")


def _seguito(collegamenti: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """Il corpo della pagina dopo. L'indirizzo resta il nostro, non quello della risposta."""
    for c in collegamenti:
        if c.get("rel") == "next":
            corpo: dict[str, Any] = c["body"]
            return corpo
    return None


def _scena(item: dict[str, Any], cfg: AcquaVista) -> Scena:
    indirizzi = [str(item["assets"][nome]["href"]) for nome in _RASTER]
    if fuori := [u for u in indirizzi if not u.startswith(cfg.archivio)]:
        raise ValueError(f"indirizzo GFM fuori dall'archivio: {fuori[0]}")
    quando = datetime.fromisoformat(item["properties"]["datetime"])
    return Scena(str(item["id"]), quando, *indirizzi)


async def leggi(url: str, area: Riquadro, pixel: int) -> NDArray[np.uint8]:
    """Il raster sul quadrato dell'area, ``pixel`` per lato; fuori dai dati è ``VUOTO``."""
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_bounds
    from rasterio.warp import Resampling, reproject

    dati = (await fetch_with_retry("GET", url)).content
    fuori = np.full((pixel, pixel), VUOTO, dtype="uint8")
    with MemoryFile(dati) as memoria, memoria.open() as src:
        reproject(
            rasterio.band(src, 1),
            fuori,
            src_nodata=VUOTO,
            dst_nodata=VUOTO,
            dst_transform=from_bounds(area.x0, area.y0, area.x1, area.y1, pixel, pixel),
            dst_crs=CRS_MAPPA,
            # Sono classi: una media fra «allagato» ed «escluso» non vuol dire niente.
            resampling=Resampling.nearest,
        )
    return fuori
