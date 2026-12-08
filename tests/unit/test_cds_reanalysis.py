"""Pioggia oraria ERA5 e CERRA dal CDS (#856), su file NetCDF finti.

Quello che conta è la forma della serie (l'ora che *finisce* al timestamp,
come Open-Meteo), la disaccumulazione di CERRA fra anticipi, e che un nodo
non misurato torni vuoto invece che a zero.
"""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from limen.integrations.copernicus import cds_reanalysis as cds
from limen.integrations.copernicus.cds_reanalysis import CdsProduct, CdsRainClient

nc = pytest.importorskip("netCDF4")

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _write_era5(path: Path, day: date, mm_per_hour: float, *, nan_hour: int | None = None) -> None:
    lats = np.array([41.0, 40.75, 40.5])
    lons = np.array([16.0, 16.25, 16.5])
    with nc.Dataset(path, "w") as ds:
        ds.createDimension("valid_time", 24)
        ds.createDimension("latitude", 3)
        ds.createDimension("longitude", 3)
        t = ds.createVariable("valid_time", "i8", ("valid_time",))
        t.units = "seconds since 1970-01-01"
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        t[:] = [int((start + timedelta(hours=h) - _EPOCH).total_seconds()) for h in range(24)]
        ds.createVariable("latitude", "f8", ("latitude",))[:] = lats
        ds.createVariable("longitude", "f8", ("longitude",))[:] = lons
        tp = ds.createVariable(
            "tp", "f4", ("valid_time", "latitude", "longitude"), fill_value=np.nan
        )
        data = np.full((24, 3, 3), mm_per_hour / 1000.0, dtype="f4")
        if nan_hour is not None:
            data[nan_hour, :, :] = np.nan
        tp[:] = data


def _write_cerra(path: Path, day: date, lead_mm: tuple[float, float, float]) -> None:
    """Accumuli dall'inizio della corsa: ``lead_mm`` agli anticipi 1, 2, 3 h."""
    lat2d, lon2d = np.meshgrid(np.array([40.5, 40.55]), np.array([16.0, 16.05]), indexing="ij")
    with nc.Dataset(path, "w") as ds:
        ds.createDimension("time", 8)
        ds.createDimension("step", 3)
        ds.createDimension("y", 2)
        ds.createDimension("x", 2)
        t = ds.createVariable("time", "i8", ("time",))
        t.units = "seconds since 1970-01-01"
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        t[:] = [int((start + timedelta(hours=h) - _EPOCH).total_seconds()) for h in range(0, 24, 3)]
        s = ds.createVariable("step", "f8", ("step",))
        s.units = "hours"
        s[:] = [1.0, 2.0, 3.0]
        ds.createVariable("latitude", "f8", ("y", "x"))[:] = lat2d
        ds.createVariable("longitude", "f8", ("y", "x"))[:] = lon2d
        tp = ds.createVariable("tp", "f4", ("time", "step", "y", "x"))
        data = np.zeros((8, 3, 2, 2), dtype="f4")
        for j, v in enumerate(lead_mm):
            data[:, j] = v
        tp[:] = data


def test_requests_ask_hourly_precipitation_in_netcdf() -> None:
    era5 = cds.request_for(CdsProduct.ERA5, date(2019, 11, 23))
    assert era5["variable"] == ["total_precipitation"] and len(era5["time"]) == 24
    assert era5["area"] == list(cds.ITALY_AREA) and era5["data_format"] == "netcdf"
    cerra = cds.request_for(CdsProduct.CERRA, date(2019, 11, 23))
    assert cerra["product_type"] == "forecast" and cerra["leadtime_hour"] == ["1", "2", "3"]
    assert len(cerra["time"]) == 8 and "area" not in cerra


def test_days_for_cerra_includes_the_run_of_the_day_before() -> None:
    start = datetime(2019, 11, 23, tzinfo=UTC)
    end = datetime(2019, 11, 24, tzinfo=UTC)
    assert cds.days_for(CdsProduct.ERA5, start, end) == [date(2019, 11, 23), date(2019, 11, 24)]
    assert cds.days_for(CdsProduct.CERRA, start, end)[0] == date(2019, 11, 22)


def test_era5_series_in_mm_with_hour_end_timestamps(tmp_path: Path) -> None:
    day = date(2019, 11, 23)
    path = tmp_path / "e.nc"
    _write_era5(path, day, 2.0)
    start = datetime(2019, 11, 23, tzinfo=UTC)
    (inside, outside) = cds.hourly_series(
        CdsProduct.ERA5,
        [path],
        [(16.26, 40.74), (10.0, 45.0)],
        start=start,
        end=start + timedelta(hours=23),
    )
    assert len(inside) == 24 and inside[0] == (start, pytest.approx(2.0))
    # Fuori dal riquadro: non misurato, non zero.
    assert outside == []


def test_a_missing_hour_leaves_the_node_unmeasured(tmp_path: Path) -> None:
    path = tmp_path / "e.nc"
    _write_era5(path, date(2019, 11, 23), 1.0, nan_hour=5)
    start = datetime(2019, 11, 23, tzinfo=UTC)
    (series,) = cds.hourly_series(
        CdsProduct.ERA5, [path], [(16.0, 41.0)], start=start, end=start + timedelta(hours=23)
    )
    assert series == []


def test_cerra_deaccumulates_lead_times(tmp_path: Path) -> None:
    day = date(2019, 11, 23)
    path = tmp_path / "c.nc"
    _write_cerra(path, day, (1.0, 3.0, 2.5))
    start = datetime(2019, 11, 23, tzinfo=UTC)
    (series,) = cds.hourly_series(
        CdsProduct.CERRA,
        [path],
        [(16.01, 40.51)],
        start=start,
        end=start + timedelta(days=1),
    )
    assert len(series) == 24
    assert series[0][0] == start + timedelta(hours=1)
    assert series[-1][0] == start + timedelta(days=1)
    # 1 mm la prima ora, 2 la seconda, e un accumulo che cala vale zero.
    assert [mm for _, mm in series[:3]] == pytest.approx([1.0, 2.0, 0.0])


class _FakeRetriever:
    def __init__(self, writer: Any, fail: bool = False) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._writer = writer
        self._fail = fail

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
        self.calls.append((name, request))
        if self._fail:
            raise RuntimeError("licence not accepted")
        y, m, d = (int(request[k][0]) for k in ("year", "month", "day"))
        self._writer(Path(target), date(y, m, d))


async def test_client_downloads_once_and_returns_weather_samples(tmp_path: Path) -> None:
    fake = _FakeRetriever(lambda p, d: _write_era5(p, d, 0.5))
    client = CdsRainClient(CdsProduct.ERA5, tmp_path, retriever=fake)
    start = datetime(2019, 11, 23, tzinfo=UTC)
    end = datetime(2019, 11, 24, 23, tzinfo=UTC)
    (series,) = await client.get_rainfall_grid(
        nodes=[(16.0, 41.0)], window_start=start, window_end=end
    )
    assert len(series) == 48 and series[0].precipitation_mm == pytest.approx(0.5)
    assert [c[0] for c in fake.calls] == [cds.ERA5_DATASET] * 2
    assert not list(tmp_path.rglob("*.part"))
    # Il secondo giro legge i file: nessuna nuova richiesta in coda.
    await client.get_rainfall_grid(nodes=[(16.0, 41.0)], window_start=start, window_end=end)
    assert len(fake.calls) == 2
    assert client.source == "cds:era5"


async def test_client_degrades_to_empty_series(tmp_path: Path) -> None:
    fake = _FakeRetriever(lambda p, d: None, fail=True)
    client = CdsRainClient(CdsProduct.CERRA, tmp_path, retriever=fake)
    start = datetime(2019, 11, 23, tzinfo=UTC)
    out = await client.get_rainfall_grid(
        nodes=[(16.0, 41.0), (15.0, 40.0)], window_start=start, window_end=start
    )
    assert out == [[], []]
    assert not list(tmp_path.rglob("*.nc"))


# ---------------------------------------------------------------------------
# ERA5 per punto (serie ARCO)
# ---------------------------------------------------------------------------
def _write_timeseries_zip(path: Path, cell: tuple[float, float], year: int, mm: float) -> None:
    """Come la consegna il CDS: uno zip con un CSV ``valid_time,tp,latitude,longitude``."""
    lon, lat = cell
    start = datetime(year, 1, 1)
    rows = ["valid_time,tp,latitude,longitude"]
    for h in range(24 * 3):
        t = start + timedelta(hours=h)
        tp = "" if h == 30 else f"{mm / 1000.0}"
        rows.append(f"{t:%Y-%m-%d %H:%M:%S},{tp},{lat},{lon}")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("reanalysis-era5-single-levels-timeseries-x.csv", "\n".join(rows))


class _FakePointRetriever:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def retrieve(self, name: str, request: dict[str, Any], target: str) -> None:
        assert name == cds.ERA5_TIMESERIES_DATASET
        self.calls.append(request)
        loc = request["location"]
        year = int(request["date"][0][:4])
        _write_timeseries_zip(Path(target), (loc["longitude"], loc["latitude"]), year, 1.5)


def test_nodes_snap_to_the_era5_cell() -> None:
    assert cds.era5_cell((16.21, 40.63)) == (16.25, 40.75)
    assert cds.timeseries_request((9.0, 44.5), 2019)["date"] == ["2019-01-01/2019-12-31"]


async def test_point_client_shares_a_file_per_cell_and_year(tmp_path: Path) -> None:
    fake = _FakePointRetriever()
    client = cds.CdsEra5PointClient(tmp_path, retriever=fake)
    start = datetime(2019, 1, 1, tzinfo=UTC)
    end = datetime(2019, 1, 1, 23, tzinfo=UTC)
    a, b = await client.get_rainfall_grid(
        nodes=[(16.21, 40.63), (16.29, 40.71)], window_start=start, window_end=end
    )
    # Due nodi a 0,1° nella stessa cella ERA5: una sola richiesta.
    assert len(fake.calls) == 1
    assert len(a) == 24 and a[0].timestamp == start and a[0].precipitation_mm == pytest.approx(1.5)
    assert a == b
    await client.get_rainfall_grid(nodes=[(16.21, 40.63)], window_start=start, window_end=end)
    assert len(fake.calls) == 1


async def test_point_client_an_empty_hour_leaves_the_node_unmeasured(tmp_path: Path) -> None:
    client = cds.CdsEra5PointClient(tmp_path, retriever=_FakePointRetriever())
    start = datetime(2019, 1, 2, tzinfo=UTC)
    (series,) = await client.get_rainfall_grid(
        nodes=[(16.0, 41.0)], window_start=start, window_end=start + timedelta(hours=12)
    )
    # L'ora 30 (2/1 06:00) è vuota nel CSV: non è zero, è non misurata.
    assert series == []


def _write_cerra_valid_time(path: Path, day: date, lead_mm: tuple[float, float, float]) -> None:
    """La forma del file vero del CDS: solo ``valid_time`` (01 … 00 del giorno dopo)."""
    lat2d, lon2d = np.meshgrid(np.array([40.5, 40.55]), np.array([16.0, 16.05]), indexing="ij")
    with nc.Dataset(path, "w") as ds:
        ds.createDimension("valid_time", 24)
        ds.createDimension("y", 2)
        ds.createDimension("x", 2)
        t = ds.createVariable("valid_time", "i8", ("valid_time",))
        t.units = "seconds since 1970-01-01"
        start = datetime(day.year, day.month, day.day, tzinfo=UTC)
        t[:] = [int((start + timedelta(hours=h) - _EPOCH).total_seconds()) for h in range(1, 25)]
        ds.createVariable("latitude", "f8", ("y", "x"))[:] = lat2d
        # Longitudini 0-360, come nel file vero.
        ds.createVariable("longitude", "f8", ("y", "x"))[:] = lon2d
        tp = ds.createVariable("tp", "f4", ("valid_time", "y", "x"))
        data = np.zeros((24, 2, 2), dtype="f4")
        for k in range(24):
            data[k] = lead_mm[k % 3]
        tp[:] = data


def test_cerra_reads_the_cds_layout_with_runs_and_leads_merged(tmp_path: Path) -> None:
    day = date(2019, 11, 23)
    path = tmp_path / "c.nc"
    _write_cerra_valid_time(path, day, (1.0, 3.0, 6.0))
    start = datetime(2019, 11, 23, tzinfo=UTC)
    (series,) = cds.hourly_series(
        CdsProduct.CERRA, [path], [(16.01, 40.51)], start=start, end=start + timedelta(days=1)
    )
    assert len(series) == 24
    assert series[0][0] == start + timedelta(hours=1)
    assert series[-1][0] == start + timedelta(days=1)
    assert [mm for _, mm in series[:4]] == pytest.approx([1.0, 2.0, 3.0, 1.0])
    assert sum(mm for _, mm in series) == pytest.approx(48.0)
