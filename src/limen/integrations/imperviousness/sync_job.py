"""Fill ``cell_static_factors.imperviousness_norm`` from a CLMS raster."""

from __future__ import annotations

import os
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.integrations.corine.sync_job import CORINE_RASTER_ENV

log = get_logger(__name__)

IMPERVIOUSNESS_RASTER_ENV = "LIMEN_IMPERVIOUSNESS_RASTER"

#: CLMS ships the layer as a percentage, 0-100. Its raster attribute table
#: declares exactly one sentinel, 255 = "outside area", but the EEA export path
#: also emits 240 in places (measured: 0.17 % of the Italian mosaic, absent
#: from the RAT). So the filter is a **range**, not a list of known sentinels:
#: anything outside 0-100 is "unknown", which is the only safe reading of a
#: value the product does not define — and it needs no nodata tag, which the
#: mosaics do not always carry.
_VALID_MAX = 100.0

#: Lagune, estuari e mare nei codici CORINE. Lo 0 resta terra: è l'estero, che le celle di
#: confine toccano e che il prodotto Copernicus misura.
_SEA_CLASSES = (521, 522, 523)

#: Sotto questa quota di terra la media poggerebbe su pochi pixel (un molo, uno scoglio) e si
#: tiene quella della cella intera. Lo stesso quarto di cella di `water_wetness.MIN_PIXELS`.
MIN_LAND_SHARE = 0.25


def corine_raster_path() -> Path | None:
    """Il CORINE che dice dov'è il mare, o ``None`` se questo deployment non ce l'ha."""
    value = os.environ.get(CORINE_RASTER_ENV)
    return Path(value) if value and Path(value).is_file() else None


def _resolve_raster_path(override: Path | str | None) -> Path | None:
    if override is not None:
        return Path(override)
    env_value = os.environ.get(IMPERVIOUSNESS_RASTER_ENV)
    return Path(env_value) if env_value else None


async def _cell_geometries(aoi_id: str) -> dict[str, Any]:
    async with acquire() as conn:
        rows = await conn.fetch("SELECT id, geom FROM grid_cells WHERE aoi_id = $1", aoi_id)
    return {str(r["id"]): r["geom"] for r in rows if r["geom"] is not None}


def cell_means(
    *,
    raster_path: Path,
    cells: dict[str, Any],
    src_crs_epsg: int = 4326,
    corine_path: Path | None = None,
) -> dict[str, float]:
    """Mean sealed fraction in [0, 1] per cell, skipping cells with no pixels.

    With ``corine_path`` the mean is over the land of the cell: the product gives the
    sea 0 %, so a town on the coast would look half as sealed as it is.

    Absent from the result rather than zero: a cell the mosaic does not cover
    is *unknown*, and writing 0 there would claim it is entirely permeable —
    which would silently suppress the urban amplification exactly where the
    data is missing.
    """
    try:
        import numpy as np
        import rasterio
        from rasterio.crs import CRS
        from rasterio.mask import mask as raster_mask
        from rasterio.vrt import WarpedVRT
    except ImportError as exc:  # pragma: no cover — rasterio is a core dep
        raise RuntimeError("rasterio required for imperviousness zonal stats") from exc

    from limen.integrations.dem.zonal import geom_reprojector

    path = Path(raster_path)
    if not path.exists():
        raise FileNotFoundError(f"imperviousness raster not found: {path}")

    out: dict[str, float] = {}
    corine_seen = False
    with ExitStack() as stack:
        src = stack.enter_context(rasterio.open(path))
        corine = None
        if corine_path is not None:
            corine = stack.enter_context(
                WarpedVRT(
                    stack.enter_context(rasterio.open(corine_path)),
                    crs=src.crs,
                    transform=src.transform,
                    width=src.width,
                    height=src.height,
                )
            )
        src_crs = CRS.from_epsg(src_crs_epsg)
        reproject = geom_reprojector(src_crs=src_crs, dst_crs=src.crs)
        for cell_id, geom in cells.items():
            projected = reproject(geom)
            try:
                data, _ = raster_mask(src, [projected], crop=True, filled=False)
            except ValueError as exc:
                # Solo «fuori dal raster» è un dato mancante. Un file illeggibile deve
                # fermare il passo: scritto come assenza cancellerebbe valori buoni.
                if "overlap" not in str(exc):
                    raise
                continue
            band = data[0].astype("float32", copy=False)
            mask = np.ma.getmaskarray(band) if isinstance(band, np.ma.MaskedArray) else None
            arr = np.where(mask, np.nan, band) if mask is not None else band
            arr = np.where((arr >= 0.0) & (arr <= _VALID_MAX), arr, np.nan)
            valid = ~np.isnan(arr)
            if not valid.any():
                continue
            if corine is not None:
                classes, _ = raster_mask(corine, [projected], crop=True, filled=False)
                codes = np.ma.getdata(classes[0])
                corine_seen = corine_seen or bool(((codes >= 111) & (codes <= 523)).any())
                sea = np.isin(codes, _SEA_CLASSES)
                # I moli stanno nel mare di CORINE: dove c'è cemento non è acqua.
                land = valid & (~sea | (arr > 0))
                if land.sum() >= MIN_LAND_SHARE * valid.sum():
                    arr = np.where(land, arr, np.nan)
            out[cell_id] = float(np.nanmean(arr)) / _VALID_MAX
    if corine_path is not None and out and not corine_seen:
        log.warning("imperviousness.corine_senza_classi", path=str(corine_path), cells=len(out))
    return out


async def sync_imperviousness_for_aois(
    *, aoi_ids: list[str], raster_path: Path | str | None = None
) -> int:
    """Write the sealed fraction for every cell of ``aoi_ids``. Returns rows written."""
    path = _resolve_raster_path(raster_path)
    if path is None:
        log.info("static_bootstrap.skip", step="imperviousness", reason="no raster configured")
        return 0
    if not path.exists():
        log.warning(
            "static_bootstrap.skip", step="imperviousness", reason="raster missing", path=str(path)
        )
        return 0

    corine = corine_raster_path()
    if corine is None:
        log.warning("imperviousness.senza_corine", effetto="il mare conta come suolo permeabile")

    written = 0
    for aoi_id in aoi_ids:
        cells = await _cell_geometries(aoi_id)
        if not cells:
            continue
        means = cell_means(raster_path=path, cells=cells, corine_path=corine)
        if not means:
            log.warning("imperviousness.no_coverage", aoi_id=aoi_id, cells=len(cells))
            continue
        missing = [cell_id for cell_id in cells if cell_id not in means]
        async with acquire() as conn:
            cleared = await conn.fetchval(
                """
                SELECT count(*) FROM cell_static_factors
                 WHERE cell_id = ANY($1::text[]) AND imperviousness_norm IS NOT NULL
                """,
                missing,
            )
            if cleared:
                log.warning("imperviousness.cells_cleared", aoi_id=aoi_id, cells=cleared)
            await conn.executemany(
                """
                UPDATE cell_static_factors
                   SET imperviousness_norm = $2, updated_at = now()
                 WHERE cell_id = $1
                """,
                # Anche le celle senza dato: il valore di una mappa precedente non deve
                # restare con l'etichetta di quella nuova.
                [(cell_id, means.get(cell_id)) for cell_id in cells],
            )
        written += len(means)
        log.info("imperviousness.aoi.done", aoi_id=aoi_id, cells_written=len(means))
    return written


__all__ = [
    "IMPERVIOUSNESS_RASTER_ENV",
    "MIN_LAND_SHARE",
    "cell_means",
    "corine_raster_path",
    "sync_imperviousness_for_aois",
]
