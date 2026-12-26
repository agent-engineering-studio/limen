"""Il suolo sigillato 2024 da WEkEO: le tessere che toccano le celle, un raster solo.

Lo stesso prodotto del 2018 (densità, 100 m, EPSG:3035, 0-100), distribuito a
tessere da 100 km. Serve l'account WEkEO gratuito. O tutte le tessere del
catalogo arrivano, o il file non si scrive: quelle già scaricate restano e il
giro dopo riprende da lì. Una tessera che nel catalogo non c'è (mare) si
registra e lascia le sue celle senza dato, mai a zero.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.integrations.wekeo import IMPERVIOUSNESS, Product, TooManyError, Wekeo, WekeoError

log = get_logger(__name__)

SOURCE_2024 = "https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4"
YEAR = "2024"
_QUERY = {
    "dataset_id": IMPERVIOUSNESS,
    "productType": "Imperviousness Density",
    "resolution": "100m",
    "year": YEAR,
}
_TILE = re.compile(r"E\d{2}N\d{2}")
_CONCURRENCY = 3
#: Ogni divisione dimezza i lati: dopo sei il riquadro è più piccolo di una tessera.
_MAX_SPLITS = 6

Box = tuple[float, float, float, float]


async def grid_tiles() -> tuple[set[str], Box] | None:
    """Le tessere da 100 km che toccano le celle seminate, e il loro riquadro in gradi."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            WITH b AS (SELECT ST_Transform(geom, 3035) AS g FROM grid_cells)
            SELECT DISTINCT 'E' || e || 'N' || n AS tile
              FROM b,
                   generate_series(floor(ST_XMin(g) / 100000)::int,
                                   floor(ST_XMax(g) / 100000)::int) AS e,
                   generate_series(floor(ST_YMin(g) / 100000)::int,
                                   floor(ST_YMax(g) / 100000)::int) AS n
            """
        )
        box = await conn.fetchrow(
            "SELECT ST_XMin(e) AS x0, ST_YMin(e) AS y0, ST_XMax(e) AS x1, ST_YMax(e) AS y1 "
            "FROM (SELECT ST_Extent(geom) AS e FROM grid_cells) s"
        )
    if not rows:
        return None
    return (
        {str(r["tile"]) for r in rows},
        (float(box["x0"]), float(box["y0"]), float(box["x1"]), float(box["y1"])),
    )


async def _products(client: Wekeo, box: Box, splits: int = _MAX_SPLITS) -> list[Product]:
    query: Mapping[str, Any] = {**_QUERY, "bbox": list(box)}
    try:
        return await client.search(query)
    except TooManyError:
        if splits == 0:
            raise
    w, s, e, n = box
    x, y = (w + e) / 2, (s + n) / 2
    found: list[Product] = []
    for part in ((w, s, x, y), (x, s, e, y), (w, y, x, n), (x, y, e, n)):
        found += await _products(client, part, splits - 1)
    return found


def _mosaic(files: Sequence[Path], dest: Path) -> None:
    import numpy as np
    import rasterio
    from rasterio.merge import merge

    for path in files:
        with rasterio.open(path) as src:
            if src.crs is None or src.crs.to_epsg() != 3035 or src.res != (100.0, 100.0):
                raise WekeoError(f"{path.name}: non è un raster EPSG:3035 a 100 m")
    data, transform = merge(files, nodata=255)
    # Fuori da 0-100 il prodotto non è un valore: resta «senza dato», mai zero.
    band = np.where(data[0] <= 100, data[0], 255).astype("uint8")
    part = dest.with_suffix(".part")
    with rasterio.open(
        part,
        "w",
        driver="GTiff",
        width=band.shape[1],
        height=band.shape[0],
        count=1,
        dtype="uint8",
        crs="EPSG:3035",
        transform=transform,
        nodata=255,
        compress="deflate",
        tiled=True,
    ) as dst:
        dst.write(band, 1)
        dst.update_tags(source=SOURCE_2024, valid_range="0,100", limen_layer="clms_imd_2024")
    part.replace(dest)


async def fetch_2024(client: Wekeo, dest: Path) -> Path | None:
    """Il mosaico 2024 in ``dest``; ``None`` se nessuna cella è seminata."""
    area = await grid_tiles()
    if area is None:
        log.warning("imperviousness.fetch.skip", reason="no seeded AOI to cover")
        return None
    tiles, box = area
    await client.login()
    products: dict[str, Product] = {}
    for p in await _products(client, box):
        if YEAR not in p.id or "100m" not in p.id:
            raise WekeoError(f"prodotto di un altro anno o risoluzione: {p.id}")
        tile = _TILE.search(p.id)
        if tile and tile[0] in tiles:
            # Se il catalogo offre due revisioni, la più recente: _R02 dopo _R01.
            products[tile[0]] = max(p, products.get(tile[0], p), key=lambda q: q.id)
    if not products:
        raise WekeoError("nessuna tessera 2024 per le celle seminate")
    if missing := sorted(tiles - products.keys()):
        log.warning("imperviousness.fetch.tiles_missing", tiles=missing)

    folder = dest.parent / "tiles"
    slots = asyncio.Semaphore(_CONCURRENCY)

    async def one(product: Product) -> list[Path]:
        async with slots:
            manifest = await client.fetch(product, folder)
        target = folder / Path(product.id).name
        return [target / name for name in manifest["files"] if name.lower().endswith(".tif")]

    log.info("imperviousness.fetch.start", tiles=len(products), dest=str(dest))
    done = await asyncio.gather(
        *(one(products[t]) for t in sorted(products)), return_exceptions=True
    )
    # Le altre tessere finiscono comunque: il prossimo giro non le richiede.
    failed = [r for r in done if isinstance(r, BaseException)]
    if failed:
        raise failed[0]
    files = [path for r in done if not isinstance(r, BaseException) for path in r]
    dest.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(_mosaic, files, dest)
    log.info("imperviousness.fetch.done", path=str(dest), tiles=len(files))
    return dest


__all__ = ["SOURCE_2024", "fetch_2024", "grid_tiles"]
