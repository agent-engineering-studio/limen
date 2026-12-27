"""Le mappe dell'acqua di Copernicus GFM dal catalogo aperto di EODC: niente chiavi, niente costo.

L'impronta di un prodotto nel catalogo è quella della **tessera**, non della scena:
se il satellite ha guardato l'area lo dicono solo i pixel. Chi chiama legge prima il
raster dell'allagato, che pesa poco, e gli altri solo per un passaggio che c'è.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import numpy as np
from pydantic import AwareDatetime, BaseModel

from limen.core.satellite_images import CRS_MAPPA, AcquaVista, Riquadro
from limen.core.satellite_water import VUOTO, Scena
from limen.integrations._http import fetch_with_retry

if TYPE_CHECKING:
    from numpy.typing import NDArray


class _Raster(BaseModel):
    href: str


class _Assets(BaseModel):
    ensemble_flood_extent: _Raster
    exclusion_mask: _Raster
    reference_water_mask: _Raster


class _Proprieta(BaseModel):
    datetime: AwareDatetime


class _Item(BaseModel):
    id: str
    properties: _Proprieta
    assets: _Assets


class _Collegamento(BaseModel):
    rel: str
    body: dict[str, Any] | None = None


class _Pagina(BaseModel):
    features: list[_Item]
    links: list[_Collegamento] = []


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
        risposta = await fetch_with_retry("POST", cfg.catalogo, json=corpo)
        pagina = _Pagina.model_validate_json(risposta.content)
        scene += [_scena(i, cfg) for i in pagina.features if dal <= i.properties.datetime <= al]
        # L'indirizzo della pagina dopo resta il nostro, non quello della risposta.
        corpo = next((c.body for c in pagina.links if c.rel == "next"), None)
        if corpo is None:
            return scene
    raise ValueError(f"il catalogo GFM ha più di {cfg.pagine_max} pagine")


def _scena(item: _Item, cfg: AcquaVista) -> Scena:
    a = item.assets
    indirizzi = [
        r.href for r in (a.ensemble_flood_extent, a.exclusion_mask, a.reference_water_mask)
    ]
    if fuori := [u for u in indirizzi if not u.startswith(cfg.archivio)]:
        raise ValueError(f"indirizzo GFM fuori dall'archivio: {fuori[0]}")
    return Scena(item.id, item.properties.datetime, *indirizzi)


async def leggi(url: str, area: Riquadro, pixel: int) -> NDArray[np.uint8]:
    """Il raster sul quadrato dell'area, ``pixel`` per lato; fuori dai dati è ``VUOTO``."""
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_bounds
    from rasterio.warp import Resampling, reproject

    dati = (await fetch_with_retry("GET", url, follow_redirects=False)).content
    fuori = np.full((pixel, pixel), VUOTO, dtype="uint8")
    with MemoryFile(dati) as memoria, memoria.open(driver="GTiff") as src:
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
