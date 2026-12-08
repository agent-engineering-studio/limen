"""Pioggia oraria ERA5 e CERRA dal Climate Data Store di Copernicus (#856).

L'istanza Open-Meteo propria risponde ``null`` a ogni ora per ``cerra`` (non è
sul bucket AWS): le feature di pioggia del ML restavano vuote (#833). Il CDS
serve tutte e due le rianalisi con lo stesso token ECMWF dell'EWDS e licenza
CC-BY 4.0. Qui si scaricano e si leggono in serie orarie per nodo, con la
stessa forma di ``OpenMeteoHttpClient.get_rainfall_grid``: un
``WeatherSample`` per ora, il cui ``timestamp`` chiude l'ora di pioggia.

Due prodotti, due forme:

* **ERA5** (``reanalysis-era5-single-levels``): ``total_precipitation`` in
  metri, già l'accumulo dell'ora che finisce a ``valid_time``; griglia
  regolare 0,25° ritagliata sull'Italia dal CDS.
* **CERRA** (``reanalysis-cerra-single-levels``): la pioggia c'è solo nelle
  *previsioni*, accumulata dall'inizio della corsa (kg m⁻² = mm). Le corse
  partono ogni tre ore; con gli anticipi 1, 2 e 3 h ogni ora del giorno è
  coperta, e la pioggia dell'ora è la differenza fra due anticipi. Griglia
  Lambert di 5,5 km con latitudine e longitudine 2-D, e il CDS **non** la
  ritaglia: il file copre l'Europa intera (38 MB al giorno per la sola
  pioggia, misurato l'8/12/2026).
* **ERA5 per punto** (``reanalysis-era5-single-levels-timeseries``, in fondo
  al modulo): la stessa ERA5 come serie oraria per punto, fuori dalla coda
  dei campi. È quella che usa ``limen train`` con ``cds-era5``.

Un file per (prodotto, giorno) nella cartella: un giorno già scaricato non si
richiede più, e un download interrotto non lascia un file buono a metà.

Mancante non è zero: un nodo fuori dalla griglia, o con un'ora senza valore
nella finestra, torna con la serie **vuota**, come il nodo che Open-Meteo non
misura. Il percorso è di lettura: un errore (coda, licenza, file) degrada a
serie vuote e logga ``integration.degraded``, non alza mai.

``cdsapi`` e ``netCDF4`` sono nel gruppo facoltativo ``copernicus``, importati
solo quando servono. ``cdsapi`` parla alla coda del CDS e non passa da
``_http`` (la stessa eccezione dell'EWDS, `.claude/rules/integrations.md`).
"""

from __future__ import annotations

import asyncio
import csv
import importlib
import io
import time
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

import numpy as np
from glofas_ewds import Retriever, cdsapi_client

from limen.core.logging import get_logger
from limen.integrations.openmeteo.dtos import WeatherSample

log = get_logger(__name__)

#: L'API del CDS: la stessa chiave dell'EWDS, un altro indirizzo.
CDS_URL: Final = "https://cds.climate.copernicus.eu/api"
ERA5_DATASET: Final = "reanalysis-era5-single-levels"
CERRA_DATASET: Final = "reanalysis-cerra-single-levels"
#: Nord, ovest, sud, est: il riquadro dell'Italia che ERA5 accetta come ``area``.
ITALY_AREA: Final = (47.2, 6.6, 35.4, 18.6)
#: Le corse CERRA e gli anticipi che, insieme, coprono le 24 ore del giorno.
_CERRA_RUNS: Final = tuple(range(0, 24, 3))
_CERRA_LEADS: Final = (1, 2, 3)
#: Oltre mezza maglia dal nodo la cella più vicina non è più la sua.
_MAX_DISTANCE_DEG: Final = {"era5": 0.125 * 1.5, "cerra": 0.05 * 1.5}

Node = tuple[float, float]
"""``(lon, lat)``, come i nodi di ``build_rain_nodes``."""


class CdsProduct(StrEnum):
    """La rianalisi da chiedere al CDS."""

    ERA5 = "era5"
    CERRA = "cerra"

    @property
    def dataset(self) -> str:
        return ERA5_DATASET if self is CdsProduct.ERA5 else CERRA_DATASET


def request_for(product: CdsProduct, day: date) -> dict[str, Any]:
    """La richiesta CDS della pioggia oraria di ``day``."""
    common: dict[str, Any] = {
        "variable": ["total_precipitation"],
        "year": [f"{day.year}"],
        "month": [f"{day.month:02d}"],
        "day": [f"{day.day:02d}"],
        "data_format": "netcdf",
    }
    if product is CdsProduct.ERA5:
        return {
            **common,
            "product_type": ["reanalysis"],
            "time": [f"{h:02d}:00" for h in range(24)],
            "download_format": "unarchived",
            "area": list(ITALY_AREA),
        }
    return {
        **common,
        "level_type": "surface_or_atmosphere",
        "data_type": ["reanalysis"],
        "product_type": "forecast",
        "time": [f"{h:02d}:00" for h in _CERRA_RUNS],
        "leadtime_hour": [str(h) for h in _CERRA_LEADS],
    }


def file_for(folder: Path, product: CdsProduct, day: date) -> Path:
    return folder / product.value / f"{product.value}_tp_{day.isoformat()}.nc"


def download_day(folder: Path, product: CdsProduct, day: date, *, client: Retriever) -> Path:
    """Il file di ``day``; se c'è già non si richiede. Alza se la coda fallisce."""
    target = file_for(folder, product, day)
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    started = time.monotonic()
    log.info("cds.download", dataset=product.dataset, day=day.isoformat())
    client.retrieve(product.dataset, request_for(product, day), str(partial))
    partial.replace(target)
    log.info(
        "cds.downloaded",
        dataset=product.dataset,
        day=day.isoformat(),
        bytes=target.stat().st_size,
        seconds=round(time.monotonic() - started, 1),
    )
    return target


def _netcdf4() -> Any:
    return importlib.import_module("netCDF4")


def _times(var: Any, nc: Any) -> list[datetime]:
    units = getattr(var, "units", "seconds since 1970-01-01")
    values = np.atleast_1d(np.asarray(var[:]))
    converted = nc.num2date(values.ravel(), units, only_use_cftime_datetimes=False)
    return [
        datetime(t.year, t.month, t.day, t.hour, t.minute, tzinfo=UTC)
        for t in np.atleast_1d(converted)
    ]


def _lead_hours(var: Any) -> list[int]:
    """Gli anticipi in ore, qualunque unità dichiari il file."""
    values = np.atleast_1d(np.asarray(var[:], dtype=float))
    units = str(getattr(var, "units", "hours")).lower()
    if units.startswith("second"):
        values = values / 3600.0
    elif units.startswith("minute"):
        values = values / 60.0
    elif units.startswith("day"):
        values = values * 24.0
    return [round(v) for v in values]


@dataclass(frozen=True, slots=True)
class _Field:
    """Un file letto: la pioggia oraria ``[ora, punto]`` sui punti dei nodi."""

    hours: list[datetime]
    mm: Any  # np.ndarray [len(hours), len(nodes)], NaN = mancante


def nearest_points(
    lats: Any, lons: Any, nodes: Sequence[Node], *, max_distance_deg: float
) -> list[int | None]:
    """Per ogni nodo l'indice piatto del punto di griglia più vicino, o ``None``."""
    lat = np.asarray(lats, dtype=float).ravel()
    lon = np.asarray(lons, dtype=float).ravel()
    lon = np.where(lon > 180.0, lon - 360.0, lon)
    out: list[int | None] = []
    for node_lon, node_lat in nodes:
        dx = (lon - node_lon) * np.cos(np.radians(node_lat))
        d2 = dx * dx + (lat - node_lat) ** 2
        k = int(np.argmin(d2))
        out.append(k if d2[k] <= max_distance_deg**2 else None)
    return out


def _grid(ds: Any) -> tuple[Any, Any]:
    lats = np.asarray(ds.variables["latitude"][:], dtype=float)
    lons = np.asarray(ds.variables["longitude"][:], dtype=float)
    if lats.ndim == 1:
        lons, lats = np.meshgrid(lons, lats)
    return lats, lons


def _precipitation(ds: Any) -> Any:
    for name in ("tp", "total_precipitation"):
        if name in ds.variables:
            return ds.variables[name]
    raise KeyError("total_precipitation assente dal file")


def read_era5(path: Path, nodes: Sequence[Node]) -> _Field:
    """L'ora che finisce a ``valid_time``, in mm, nella cella di ogni nodo."""
    nc = _netcdf4()
    with nc.Dataset(path) as ds:
        lats, lons = _grid(ds)
        idx = nearest_points(lats, lons, nodes, max_distance_deg=_MAX_DISTANCE_DEG["era5"])
        tp = np.ma.filled(np.ma.asarray(_precipitation(ds)[:], dtype=float), np.nan)
        hours = _times(ds.variables["valid_time"], nc)
    flat = tp.reshape(len(hours), -1) * 1000.0
    mm = np.full((len(hours), len(nodes)), np.nan)
    for j, k in enumerate(idx):
        if k is not None:
            mm[:, j] = flat[:, k]
    return _Field(hours=hours, mm=mm)


def _cerra_steps(ds: Any, tp: Any, nc: Any) -> list[tuple[datetime, int, Any]]:
    """``(corsa, anticipo h, campo piatto)`` per ogni campo del file.

    Il NetCDF del CDS (file vero dell'8/12/2026) ha una sola dimensione
    ``valid_time``: corsa + anticipo fusi, 24 istanti dalle 01 del giorno alle
    00 del successivo, ancora **accumulati dall'inizio della corsa** (media
    0,09 → 0,18 → 0,28 mm sui tre anticipi). Con le corse ogni 3 h l'anticipo
    si ricava dall'ora: 01→1, 02→2, 03→3, 04→1, …, 00→3. Un file con corsa e
    anticipo separati (``time``/``step``, come lo dà cfgrib) si legge per
    dimensione.
    """
    dims = list(_precipitation(ds).dimensions)
    if "valid_time" in dims:
        axis = dims.index("valid_time")
        valid = _times(ds.variables["valid_time"], nc)
        flat = np.moveaxis(tp, axis, 0).reshape(len(valid), -1)
        steps: list[tuple[datetime, int, Any]] = []
        for k, t in enumerate(valid):
            lead = (t.hour - 1) % 3 + 1
            steps.append((t - timedelta(hours=lead), lead, flat[k]))
        return steps
    run_dim = next(d for d in dims if d in ("time", "forecast_reference_time"))
    lead_dim = next(d for d in dims if d in ("step", "forecast_period", "leadtime"))
    runs = _times(ds.variables[run_dim], nc)
    leads = _lead_hours(ds.variables[lead_dim])
    spatial = [d for d in dims if d not in (run_dim, lead_dim)]
    arr = np.moveaxis(tp, [dims.index(run_dim), dims.index(lead_dim)], [0, 1])
    size = int(np.prod([ds.dimensions[d].size for d in spatial]))
    arr = arr.reshape(len(runs), len(leads), size)
    return [(run, lead, arr[i, j]) for i, run in enumerate(runs) for j, lead in enumerate(leads)]


def read_cerra(path: Path, nodes: Sequence[Node]) -> _Field:
    """La pioggia di ogni ora come differenza fra anticipi consecutivi della corsa.

    Un'ora con un anticipo mancante resta NaN; un accumulo che cala (rumore
    numerico della compressione) vale zero, mai una pioggia negativa.
    """
    nc = _netcdf4()
    with nc.Dataset(path) as ds:
        lats, lons = _grid(ds)
        idx = nearest_points(lats, lons, nodes, max_distance_deg=_MAX_DISTANCE_DEG["cerra"])
        tp = np.ma.filled(np.ma.asarray(_precipitation(ds)[:], dtype=float), np.nan)
        steps = _cerra_steps(ds, tp, nc)
    cols = [k for k in idx if k is not None]
    accum: dict[tuple[datetime, int], Any] = {
        (run, lead): (field[cols] if cols else np.empty(0)) for run, lead, field in steps
    }
    hours: list[datetime] = []
    rows: list[Any] = []
    for run in sorted({r for r, _ in accum}):
        for lead in _CERRA_LEADS:
            here = accum.get((run, lead))
            before = np.zeros_like(here) if lead == 1 else accum.get((run, lead - 1))
            if here is None or before is None:
                continue
            hours.append(run + timedelta(hours=lead))
            rows.append(np.maximum(here - before, 0.0))
    mm = np.full((len(hours), len(nodes)), np.nan)
    if rows and cols:
        block = np.vstack(rows)
        c = 0
        for j, k in enumerate(idx):
            if k is not None:
                mm[:, j] = block[:, c]
                c += 1
    return _Field(hours=hours, mm=mm)


def hourly_series(
    product: CdsProduct,
    paths: Iterable[Path],
    nodes: Sequence[Node],
    *,
    start: datetime,
    end: datetime,
) -> list[list[tuple[datetime, float]]]:
    """Per ogni nodo la serie oraria ``(fine dell'ora, mm)`` fra ``start`` e ``end``.

    Un nodo fuori griglia, o con anche un'ora mancante, torna vuoto: una
    finestra con un buco darebbe aggregati più asciutti del vero.
    """
    reader = read_era5 if product is CdsProduct.ERA5 else read_cerra
    by_hour: dict[datetime, Any] = {}
    for path in paths:
        field = reader(path, nodes)
        for t, row in zip(field.hours, field.mm, strict=True):
            if start <= t <= end:
                by_hour[t] = row
    hours = sorted(by_hour)
    out: list[list[tuple[datetime, float]]] = []
    for j in range(len(nodes)):
        values = [float(by_hour[t][j]) for t in hours]
        if not values or not all(np.isfinite(values)):
            out.append([])
            continue
        out.append([(t, max(v, 0.0)) for t, v in zip(hours, values, strict=True)])
    return out


def days_for(product: CdsProduct, start: datetime, end: datetime) -> list[date]:
    """I file da avere per coprire le ore fra ``start`` e ``end``.

    ERA5 mette l'ora che finisce alle 00 nel giorno stesso; CERRA nella corsa
    delle 21 del giorno prima.
    """
    first = start.date() - timedelta(days=1 if product is CdsProduct.CERRA else 0)
    return [first + timedelta(days=i) for i in range((end.date() - first).days + 1)]


class CdsRainClient:
    """La pioggia oraria di una rianalisi CDS, con l'interfaccia della griglia Open-Meteo."""

    def __init__(
        self,
        product: CdsProduct,
        folder: Path | str,
        *,
        url: str = CDS_URL,
        key: str | None = None,
        retriever: Retriever | None = None,
    ) -> None:
        self.product = product
        self.folder = Path(folder)
        self._url, self._key = url, key
        self._retriever = retriever

    @property
    def source(self) -> str:
        """L'etichetta di provenienza delle feature che ne escono."""
        return f"cds:{self.product.value}"

    def _client(self) -> Retriever:
        if self._retriever is None:
            self._retriever = cdsapi_client(self._url, self._key)
        return self._retriever

    def _fetch(
        self, nodes: list[Node], start: datetime, end: datetime
    ) -> list[list[tuple[datetime, float]]]:
        client = self._client()
        paths = [
            download_day(self.folder, self.product, d, client=client)
            for d in days_for(self.product, start, end)
        ]
        return hourly_series(self.product, paths, nodes, start=start, end=end)

    async def get_rainfall_grid(
        self, *, nodes: list[Node], window_start: datetime, window_end: datetime
    ) -> list[list[WeatherSample]]:
        """Una serie oraria per nodo, nello stesso ordine; vuota se non misurata."""
        try:
            series = await asyncio.to_thread(self._fetch, nodes, window_start, window_end)
        except Exception as exc:
            log.warning(
                "integration.degraded",
                label=self.source,
                error=str(exc)[:300],
                error_type=type(exc).__name__,
            )
            return [[] for _ in nodes]
        empty = sum(1 for s in series if not s)
        if empty:
            log.warning(
                "integration.degraded",
                label=self.source,
                reason="node_not_measured",
                nodes=empty,
            )
        return [[WeatherSample(timestamp=t, precipitation_mm=mm) for t, mm in s] for s in series]


# ---------------------------------------------------------------------------
# ERA5 per punto: la copia ARCO del CDS
# ---------------------------------------------------------------------------
#
# I campi giornalieri passano dalla coda generale del dataset (il 7/12/2026:
# 2.909 richieste in coda, 100 in esecuzione, più di un'ora senza partire).
# `reanalysis-era5-single-levels-timeseries` serve la stessa ERA5 come serie
# per punto da un archivio ordinato per tempo: un anno o ventidue di pioggia
# oraria in una richiesta da ~30 s (misurato: 2000-2021 a Palermo, 33 s,
# 0,87 MB). Per nodi sparsi è la forma giusta. Il punto si aggancia alla
# griglia di 0,25°, così i nodi a 0,1° della stessa cella ERA5 condividono
# un file.

ERA5_TIMESERIES_DATASET: Final = "reanalysis-era5-single-levels-timeseries"
_ERA5_STEP: Final = 0.25


def era5_cell(node: Node) -> Node:
    """Il punto di griglia ERA5 (0,25°) più vicino al nodo ``(lon, lat)``."""
    lon, lat = node
    return (round(lon / _ERA5_STEP) * _ERA5_STEP, round(lat / _ERA5_STEP) * _ERA5_STEP)


def timeseries_request(cell: Node, year: int) -> dict[str, Any]:
    """La pioggia oraria di un anno in un punto."""
    lon, lat = cell
    return {
        "variable": ["total_precipitation"],
        "location": {"longitude": lon, "latitude": lat},
        "date": [f"{year}-01-01/{year}-12-31"],
        "data_format": "csv",
    }


def timeseries_file(folder: Path, cell: Node, year: int) -> Path:
    lon, lat = cell
    return folder / "era5-timeseries" / f"era5_tp_{lat:.2f}_{lon:.2f}_{year}.zip"


def download_timeseries(folder: Path, cell: Node, year: int, *, client: Retriever) -> Path:
    """Il file di (punto, anno); se c'è già non si richiede."""
    target = timeseries_file(folder, cell, year)
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    started = time.monotonic()
    client.retrieve(ERA5_TIMESERIES_DATASET, timeseries_request(cell, year), str(partial))
    partial.replace(target)
    log.info(
        "cds.downloaded",
        dataset=ERA5_TIMESERIES_DATASET,
        cell=f"{cell[1]:.2f},{cell[0]:.2f}",
        year=year,
        bytes=target.stat().st_size,
        seconds=round(time.monotonic() - started, 1),
    )
    return target


def read_timeseries(path: Path) -> dict[datetime, float]:
    """``{fine dell'ora: mm}`` dal CSV (in uno zip, come lo consegna il CDS).

    Un valore vuoto o non numerico non entra: l'ora resta mancante.
    """
    with zipfile.ZipFile(path) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".csv"))
        text = archive.read(name).decode("utf-8")
    out: dict[datetime, float] = {}
    for row in csv.DictReader(io.StringIO(text)):
        try:
            mm = float(row["tp"]) * 1000.0
        except (KeyError, TypeError, ValueError):
            continue
        if not np.isfinite(mm):
            continue
        t = datetime.fromisoformat(row["valid_time"]).replace(tzinfo=UTC)
        out[t] = max(mm, 0.0)
    return out


def _hours(start: datetime, end: datetime) -> list[datetime]:
    first = start.replace(minute=0, second=0, microsecond=0)
    if first < start:
        first += timedelta(hours=1)
    n = int((end - first).total_seconds() // 3600) + 1
    return [first + timedelta(hours=h) for h in range(max(n, 0))]


class CdsEra5PointClient(CdsRainClient):
    """ERA5 oraria per nodo dalla serie ARCO, un file per (cella 0,25°, anno)."""

    def __init__(
        self,
        folder: Path | str,
        *,
        url: str = CDS_URL,
        key: str | None = None,
        retriever: Retriever | None = None,
    ) -> None:
        super().__init__(CdsProduct.ERA5, folder, url=url, key=key, retriever=retriever)

    def _fetch(
        self, nodes: list[Node], start: datetime, end: datetime
    ) -> list[list[tuple[datetime, float]]]:
        client = self._client()
        hours = _hours(start, end)
        years = range(start.year, end.year + 1)
        by_cell: dict[Node, dict[datetime, float]] = {}
        out: list[list[tuple[datetime, float]]] = []
        for node in nodes:
            cell = era5_cell(node)
            if cell not in by_cell:
                values: dict[datetime, float] = {}
                for year in years:
                    values.update(
                        read_timeseries(download_timeseries(self.folder, cell, year, client=client))
                    )
                by_cell[cell] = values
            values = by_cell[cell]
            if not hours or any(t not in values for t in hours):
                out.append([])
                continue
            out.append([(t, values[t]) for t in hours])
        return out


__all__ = [
    "CDS_URL",
    "CERRA_DATASET",
    "ERA5_DATASET",
    "ERA5_TIMESERIES_DATASET",
    "ITALY_AREA",
    "CdsEra5PointClient",
    "CdsProduct",
    "CdsRainClient",
    "days_for",
    "download_day",
    "download_timeseries",
    "era5_cell",
    "file_for",
    "hourly_series",
    "nearest_points",
    "read_cerra",
    "read_era5",
    "read_timeseries",
    "request_for",
    "timeseries_request",
]
