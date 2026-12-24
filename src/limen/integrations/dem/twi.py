"""Indice topografico di umidità (TWI) per cella, dal DTM (#712, residuo di #815).

``TWI = ln(a / tan β)``: ``a`` è l'area contribuente specifica (pixel a monte
per il lato del pixel), β la pendenza del DTM con un minimo da configurazione.

L'accumulo è **D8** in numpy, senza dipendenze nuove: nessuna libreria
idrologica è fra quelle di Limen (né richdem, né pysheds, né whitebox). Prima
il DTM si riempie con **Priority-Flood+ε** (Barnes et al. 2014): ogni pixel
interno ottiene un vicino strettamente più basso, quindi le direzioni D8
formano un albero senza cicli e il flusso attraversa fosse e piane fino a un
bordo o al nodata. L'accumulo segue l'albero dai crinali verso valle, un fronte
per volta (algoritmo di Kahn vettorializzato).

Memoria: l'AOI non si legge mai per intero. Il DTM si media alla risoluzione
di lavoro (``resolution_m``) e si processa a riquadri di ``tile_px`` pixel per
lato con ``halo_px`` di bordo. Un riquadro tiene DTM, riempito (anche come
lista Python), direzioni, gradi entranti, accumulo, pendenza e TWI, più lo heap
del riempimento: cresce con (tile_px + 2·halo_px)² e non con l'AOI. Con i valori
di ``config/twi.yaml`` (1280 pixel per lato, 1,64 milioni) il picco misurato è
~260 MB di RSS, interprete compreso, e ~4 s per riquadro. Con ``aggregate:
median`` si tengono in più i valori dei pixel per cella fino alla fine: 4 byte
per pixel di lavoro dell'AOI (la Puglia a 25 m: ~31 milioni di pixel, ~125 MB).

Il prezzo dei riquadri: il bacino a monte che esce dal riquadro più il bordo
non conta, l'area contribuente lì è troncata. Il risultato coincide con quello
senza riquadri quando ogni bacino che drena nel nucleo sta dentro il bordo.
"""

from __future__ import annotations

import heapq
import math
import os
from collections.abc import Callable, Iterator
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import numpy as np
import yaml
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field
from shapely.geometry.base import BaseGeometry

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.integrations.dem.derivatives import slope_deg
from limen.integrations.dem.sync_job import DEM_RASTER_ENV, _load_cell_geometries

log = get_logger(__name__)

type Grid = NDArray[np.float64]

#: Gli otto vicini, in (riga, colonna).
_OFFSETS: tuple[tuple[int, int], ...] = (
    (-1, -1),
    (-1, 0),
    (-1, 1),
    (0, -1),
    (0, 1),
    (1, -1),
    (1, 0),
    (1, 1),
)


class TwiConfig(BaseModel):
    """I parametri del passo, da ``config/twi.yaml``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    resolution_m: float = Field(gt=0)
    tile_px: int = Field(gt=0)
    halo_px: int = Field(ge=0)
    min_slope_deg: float = Field(gt=0, lt=90)
    aggregate: Literal["mean", "median"]
    min_pixels: int = Field(ge=1)


@cache
def load_twi_config() -> TwiConfig:
    testo = resources.files("limen.config").joinpath("twi.yaml").read_text("utf-8")
    return TwiConfig.model_validate(yaml.safe_load(testo))


def fill_depressions(dem: Grid) -> Grid:
    """Il DTM riempito con Priority-Flood+ε; il nodata (NaN) resta NaN.

    I semi sono i pixel validi sul bordo o accanto al nodata: è da lì che
    l'acqua esce. Ogni pixel non più alto di quello che lo raggiunge viene
    alzato di un ulp sopra di lui, così nessuna piana resta senza pendenza.
    """
    rows, cols = dem.shape
    width = cols + 2
    padded = np.full((rows + 2, width), np.nan)
    padded[1:-1, 1:-1] = dem
    nan = np.isnan(padded)
    near_nan = np.zeros_like(nan)
    for dr, dc in _OFFSETS:
        near_nan[1:-1, 1:-1] |= nan[1 + dr : rows + 1 + dr, 1 + dc : cols + 1 + dc]
    seeds: list[int] = np.flatnonzero(~nan & near_nan).tolist()

    z: list[float] = padded.ravel().tolist()
    closed = bytearray(nan.ravel().tobytes())
    heap = [(z[i], i) for i in seeds]
    heapq.heapify(heap)
    for i in seeds:
        closed[i] = 1
    offsets = [dr * width + dc for dr, dc in _OFFSETS]
    nextafter = math.nextafter
    inf = math.inf
    push = heapq.heappush
    pop = heapq.heappop
    while heap:
        zc, c = pop(heap)
        for o in offsets:
            n = c + o
            if closed[n]:
                continue
            closed[n] = 1
            zn = z[n]
            if zn <= zc:
                zn = nextafter(zc, inf)
                z[n] = zn
            push(heap, (zn, n))
    out: Grid = np.asarray(z, dtype=np.float64).reshape(rows + 2, width)[1:-1, 1:-1]
    return out


def d8_receivers(filled: Grid) -> NDArray[np.int64]:
    """Per ogni pixel (indice piatto) il vicino di discesa più ripida; -1 se esce."""
    rows, cols = filled.shape
    padded = np.full((rows + 2, cols + 2), np.nan)
    padded[1:-1, 1:-1] = filled
    best = np.zeros((rows, cols))
    receivers = np.full((rows, cols), -1, dtype=np.int64)
    r_idx, c_idx = np.indices((rows, cols))
    for dr, dc in _OFFSETS:
        neighbour = padded[1 + dr : rows + 1 + dr, 1 + dc : cols + 1 + dc]
        with np.errstate(invalid="ignore"):
            drop = (filled - neighbour) / math.hypot(dr, dc)
            better = drop > best
        best = np.where(better, drop, best)
        receivers = np.where(better, (r_idx + dr) * cols + (c_idx + dc), receivers)
    out: NDArray[np.int64] = receivers.ravel()
    return out


def flow_accumulation(receivers: NDArray[np.int64], valid: NDArray[np.bool_]) -> Grid:
    """Quanti pixel validi drenano in ciascun pixel, lui compreso."""
    n = receivers.size
    acc = valid.astype(np.float64)
    indeg = np.bincount(receivers[receivers >= 0], minlength=n)
    frontier = np.flatnonzero((indeg == 0) & valid)
    while frontier.size:
        targets = receivers[frontier]
        keep = targets >= 0
        sources = frontier[keep]
        targets = targets[keep]
        np.add.at(acc, targets, acc[sources])
        np.subtract.at(indeg, targets, 1)
        frontier = np.unique(targets[indeg[targets] == 0])
    return acc


def twi_grid(dem: Grid, *, cellsize: float, min_slope_deg: float) -> Grid:
    """Il TWI di ogni pixel di ``dem`` (righe a nord in alto, lato ``cellsize`` m)."""
    valid = ~np.isnan(dem)
    receivers = d8_receivers(fill_depressions(dem))
    acc = flow_accumulation(receivers, valid.ravel()).reshape(dem.shape)
    beta = np.maximum(slope_deg(dem, cellsize=cellsize), min_slope_deg)
    with np.errstate(divide="ignore", invalid="ignore"):
        twi: Grid = np.log(acc * cellsize / np.tan(np.radians(beta)))
    twi[~valid] = np.nan
    return twi


def iter_twi_tiles(
    read: Callable[[int, int, int, int], Grid],
    shape: tuple[int, int],
    *,
    cellsize: float,
    tile_px: int,
    halo_px: int,
    min_slope_deg: float,
) -> Iterator[tuple[int, int, Grid]]:
    """Il TWI a riquadri: ``(riga, colonna, nucleo)`` per ogni riquadro con dati.

    ``read(riga, colonna, altezza, larghezza)`` dà il DTM di quella finestra,
    NaN dove manca: il riquadro più il bordo è tutto ciò che sta in memoria.
    """
    rows, cols = shape
    for r0 in range(0, rows, tile_px):
        r1 = min(r0 + tile_px, rows)
        wr0, wr1 = max(0, r0 - halo_px), min(rows, r1 + halo_px)
        for c0 in range(0, cols, tile_px):
            c1 = min(c0 + tile_px, cols)
            wc0, wc1 = max(0, c0 - halo_px), min(cols, c1 + halo_px)
            dem = read(wr0, wc0, wr1 - wr0, wc1 - wc0)
            if not np.any(~np.isnan(dem)):
                continue
            twi = twi_grid(dem, cellsize=cellsize, min_slope_deg=min_slope_deg)
            yield r0, c0, twi[r0 - wr0 : r1 - wr0, c0 - wc0 : c1 - wc0]


class _CellAggregate:
    """I pixel di ogni cella raccolti riquadro per riquadro."""

    def __init__(self, n_cells: int, how: Literal["mean", "median"]) -> None:
        self._n = n_cells
        self._how = how
        self._count = np.zeros(n_cells, dtype=np.int64)
        self._sum = np.zeros(n_cells)
        self._values: dict[int, list[NDArray[np.float32]]] = {}

    def add(self, cell_idx: NDArray[np.int64], values: Grid) -> None:
        # Un riquadro di costa può toccare una cella senza un pixel valido dentro:
        # np.split di un vettore vuoto dà un pezzo, non zero.
        if not cell_idx.size:
            return
        self._count += np.bincount(cell_idx, minlength=self._n)
        if self._how == "mean":
            self._sum += np.bincount(cell_idx, weights=values, minlength=self._n)
            return
        order = np.argsort(cell_idx, kind="stable")
        sorted_idx = cell_idx[order]
        sorted_values = values[order].astype(np.float32)
        uniq, starts = np.unique(sorted_idx, return_index=True)
        for i, chunk in zip(uniq.tolist(), np.split(sorted_values, starts[1:]), strict=True):
            self._values.setdefault(i, []).append(chunk)

    def result(self, ids: list[str], min_pixels: int) -> dict[str, float]:
        out: dict[str, float] = {}
        for i, cell_id in enumerate(ids):
            if self._count[i] < min_pixels:
                continue
            if self._how == "mean":
                out[cell_id] = float(self._sum[i] / self._count[i])
            else:
                out[cell_id] = float(np.median(np.concatenate(self._values[i])))
        return out


def cell_twi(
    *,
    raster_path: Path,
    cells: dict[str, BaseGeometry],
    config: TwiConfig,
    src_crs_epsg: int = 4326,
) -> dict[str, float]:
    """Il TWI per cella dal DTM in ``raster_path`` (CRS metrico, come per la pendenza).

    Una cella con meno di ``min_pixels`` pixel validi manca dal risultato: resta
    NULL, mai zero.
    """
    import rasterio
    import shapely
    from rasterio.crs import CRS
    from rasterio.enums import Resampling
    from rasterio.features import rasterize
    from rasterio.windows import Window
    from rasterio.windows import bounds as window_bounds

    from limen.integrations.dem.zonal import geom_reprojector

    if not cells:
        return {}
    ids = list(cells)
    with rasterio.open(raster_path) as src:
        reproject = geom_reprojector(src_crs=CRS.from_epsg(src_crs_epsg), dst_crs=src.crs)
        geoms = [reproject(cells[i]) for i in ids]
        tree = shapely.STRtree(geoms)

        native = float(abs(src.transform.a))
        factor = max(1, round(config.resolution_m / native))
        cellsize = native * factor
        minx, miny, maxx, maxy = shapely.total_bounds(geoms)
        inv = ~src.transform
        cx0, ry0 = inv * (minx, maxy)
        cx1, ry1 = inv * (maxx, miny)
        col0 = max(0, math.floor(min(cx0, cx1)))
        row0 = max(0, math.floor(min(ry0, ry1)))
        col1 = min(src.width, math.ceil(max(cx0, cx1)))
        row1 = min(src.height, math.ceil(max(ry0, ry1)))
        rows = (row1 - row0) // factor
        cols = (col1 - col0) // factor
        if rows <= 0 or cols <= 0:
            return {}

        def native_window(r0: int, c0: int, h: int, w: int) -> Any:
            return Window(col0 + c0 * factor, row0 + r0 * factor, w * factor, h * factor)

        def read(r0: int, c0: int, h: int, w: int) -> Grid:
            data = src.read(
                1,
                window=native_window(r0, c0, h, w),
                out_shape=(h, w),
                resampling=Resampling.average,
                masked=True,
            )
            out: Grid = np.ma.filled(data.astype(np.float64), np.nan)
            return out

        aggregate = _CellAggregate(len(ids), config.aggregate)
        for r0, c0, core in iter_twi_tiles(
            read,
            (rows, cols),
            cellsize=cellsize,
            tile_px=config.tile_px,
            halo_px=config.halo_px,
            min_slope_deg=config.min_slope_deg,
        ):
            h, w = core.shape
            nwin = native_window(r0, c0, h, w)
            hits = tree.query(shapely.box(*window_bounds(nwin, src.transform)))
            if not hits.size:
                continue
            burned = rasterize(
                ((geoms[int(i)], int(i) + 1) for i in hits),
                out_shape=(h, w),
                transform=src.window_transform(nwin) * src.transform.scale(factor),
                fill=0,
                dtype="int32",
            )
            sel = (burned > 0) & np.isfinite(core)
            aggregate.add(burned[sel].astype(np.int64) - 1, core[sel])
    return aggregate.result(ids, config.min_pixels)


async def sync_twi_for_aois(
    *, aoi_ids: list[str], raster_path: Path | str | None = None, config: TwiConfig | None = None
) -> int:
    """Scrive ``cell_static_factors.twi`` per ogni cella degli AOI. Ritorna le righe scritte.

    Senza DTM il passo non scrive nulla: la colonna resta NULL, mai zero.
    """
    value = raster_path if raster_path is not None else os.environ.get(DEM_RASTER_ENV)
    path = Path(value) if value else None
    if path is None or not path.exists():
        log.info(
            "static_bootstrap.skip",
            step="twi",
            reason="DTM non configurato" if path is None else "DTM assente",
        )
        return 0
    cfg = config or load_twi_config()
    written = 0
    for aoi_id in aoi_ids:
        cells = await _load_cell_geometries(aoi_id)
        values = cell_twi(raster_path=path, cells=cells, config=cfg)
        if not values:
            log.info("twi.no_coverage", aoi_id=aoi_id, cells=len(cells))
            continue
        async with acquire() as conn:
            await conn.executemany(
                "UPDATE cell_static_factors SET twi = $2, updated_at = now() WHERE cell_id = $1",
                list(values.items()),
            )
        written += len(values)
        log.info("twi.aoi.done", aoi_id=aoi_id, cells=len(cells), cells_written=len(values))
    return written


__all__ = [
    "TwiConfig",
    "cell_twi",
    "d8_receivers",
    "fill_depressions",
    "flow_accumulation",
    "iter_twi_tiles",
    "load_twi_config",
    "sync_twi_for_aois",
    "twi_grid",
]
