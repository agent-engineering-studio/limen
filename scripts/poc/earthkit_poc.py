"""PoC della #853: una corsa ECMWF IFS 0,25° open data letta con earthkit.

NON fa parte dell'applicazione: niente import da ``limen``, nessuna dipendenza
nel ``pyproject.toml``. Gira in un venv a parte, perché earthkit ed ecCodes
portano librerie native che l'ADR 0001 tiene fuori dall'immagine finché il PoC
non dice GO::

    uv venv /tmp/ek && uv pip install --python /tmp/ek \\
        earthkit-data ecmwf-opendata eccodes numpy
    /usr/bin/time -l /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py download --out DIR
    /usr/bin/time -l /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py extract --out DIR
    /tmp/ek/bin/python -I scripts/poc/earthkit_poc.py compare --out DIR \\
        --openmeteo http://127.0.0.1:8085

Tre passi separati, così ``/usr/bin/time -l`` misura la RAM di ciascuno:

- ``download``: **una** richiesta al portale ECMWF (una corsa, gli step 0-72),
  rispettando i limiti del portale. Il client scarica solo i campi chiesti,
  per intervalli di byte letti dall'indice, ma **globali**: il ritaglio Italia
  avviene dopo. Scrive ``manifest.json`` con byte, tempo e SHA-256.
- ``extract``: decodifica, ritaglia l'Italia, de-accumula ``tp``, porta i campi
  a passo orario e campiona due insiemi di nodi: il reticolo 0,25° dei nodi FWI
  (punto di griglia esatto) e il reticolo 0,1° dei nodi alluvione (bilineare).
- ``compare``: confronta pochi nodi con l'istanza Open-Meteo propria,
  ``models=ecmwf_ifs025``, sola lettura.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

ITALIA = {"lat": (35.0, 47.6), "lon": (6.0, 19.0)}
STEPS = list(range(0, 73, 3))
# vsw = umidità volumetrica del suolo per strato (sol 1 = 0-7 cm); sd = neve
# in equivalente d'acqua. 2d al posto dell'UR: l'UR si ricava con Magnus.
PARAMS = ["tp", "2t", "2d", "10u", "10v", "sd", "vsw", "rsn"]
N_NODI_FWI = 1450
N_NODI_ALLUVIONE = 8500
SEME = 853


def _log(**kw: Any) -> None:
    sys.stderr.write(json.dumps(kw, default=str) + "\n")


def download(out: Path, run: str | None) -> None:
    from ecmwf.opendata import Client

    out.mkdir(parents=True, exist_ok=True)
    client = Client(source="ecmwf", model="ifs", resol="0p25")
    if run is None:
        base = client.latest(type="fc", step=72, param="tp")
    else:
        base = datetime.fromisoformat(run)
    target = out / "ifs0p25.grib2"
    t0 = time.perf_counter()
    result = client.retrieve(
        date=base.strftime("%Y%m%d"),
        time=base.hour,
        type="fc",
        step=STEPS,
        param=PARAMS,
        target=str(target),
    )
    wall = time.perf_counter() - t0
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = {
        "source": "https://data.ecmwf.int/forecasts (ecmwf-opendata)",
        "model": "ifs",
        "resol": "0p25",
        "run": base.isoformat(),
        "steps": STEPS,
        "params_requested": PARAMS,
        "urls": list(getattr(result, "urls", [])),
        "bytes": target.stat().st_size,
        "sha256": digest,
        "wall_s": round(wall, 2),
        "downloaded_at": datetime.now(UTC).isoformat(),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    _log(event="download.done", **{k: manifest[k] for k in ("run", "bytes", "wall_s")})


def _lattice(spacing: float, n: int) -> np.ndarray:
    """``n`` nodi di un reticolo globale multiplo di ``spacing`` sull'Italia.

    I nodi veri dipendono dalle AOI; qui conta solo quanti sono, perché il
    costo dell'estrazione cresce col numero di nodi, non con la loro forma.
    """
    lats = np.arange(np.ceil(ITALIA["lat"][0] / spacing), np.floor(ITALIA["lat"][1] / spacing) + 1)
    lons = np.arange(np.ceil(ITALIA["lon"][0] / spacing), np.floor(ITALIA["lon"][1] / spacing) + 1)
    grid = np.array([(lo * spacing, la * spacing) for la in lats for lo in lons])
    rng = np.random.default_rng(SEME)
    idx = rng.choice(len(grid), size=min(n, len(grid)), replace=False)
    return grid[np.sort(idx)]


def _load(out: Path) -> dict[str, Any]:
    import earthkit.data as ekd

    t0 = time.perf_counter()
    ds = ekd.from_source("file", str(out / "ifs0p25.grib2")).to_fieldlist()
    geo = ds[0].geography
    lat = np.asarray(geo.distinct_latitudes())
    lon = np.asarray(geo.distinct_longitudes())
    lon = np.where(lon > 180, lon - 360, lon)
    order = np.argsort(lon)
    lon = lon[order]
    ilat = np.where((lat >= ITALIA["lat"][0]) & (lat <= ITALIA["lat"][1]))[0]
    ilon = np.where((lon >= ITALIA["lon"][0]) & (lon <= ITALIA["lon"][1]))[0]
    fields: dict[str, dict[int, np.ndarray]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for f in ds:
        name = f.metadata("shortName")
        level = f.metadata("level")
        key = name if name != "vsw" else f"vsw{level}"
        step = int(f.metadata("endStep"))
        values = f.to_numpy().reshape(len(lat), len(lon))[:, order]
        sub = values[np.ix_(ilat, ilon)]
        fields.setdefault(key, {})[step] = sub.astype(np.float64)
        if key not in meta:
            meta[key] = {
                "units": f.metadata("units"),
                "stepType": f.metadata("stepType"),
                "name": f.metadata("name"),
                "gridType": f.metadata("gridType"),
                "missing_in_italy": int(np.isnan(sub).sum()),
            }
    return {
        "lat": lat[ilat],
        "lon": lon[ilon],
        "fields": fields,
        "meta": meta,
        "decode_s": time.perf_counter() - t0,
        "run": datetime.fromisoformat(json.loads((out / "manifest.json").read_text())["run"]),
    }


def _hourly(fields: dict[str, dict[int, np.ndarray]]) -> dict[str, np.ndarray]:
    """Cubi ``(ore, lat, lon)`` a passo orario, step 0..72.

    ``tp`` è cumulata dall'inizio della corsa (in metri): si de-accumula per
    intervallo di 3 h e si spalma uniformemente sulle tre ore, che è anche la
    scelta di Open-Meteo per la pioggia di ``ecmwf_ifs025``. Le grandezze
    istantanee si interpolano linearmente fra gli step.
    """
    hours = np.arange(0, 73)
    out: dict[str, np.ndarray] = {}
    for key, by_step in fields.items():
        steps = sorted(by_step)
        cube = np.stack([by_step[s] for s in steps])
        if key == "tp":
            inc = np.diff(cube, axis=0) * 1000.0  # m -> mm per intervallo
            inc = np.clip(inc, 0.0, None)  # residui negativi del packing
            per_hour = np.repeat(inc / 3.0, 3, axis=0)
            out[key] = np.concatenate([np.zeros_like(cube[:1]), per_hour])
            continue
        flat = cube.reshape(len(steps), -1)
        interp = np.empty((len(hours), flat.shape[1]))
        for j in range(flat.shape[1]):
            interp[:, j] = np.interp(hours, steps, flat[:, j])
        out[key] = interp.reshape(len(hours), *cube.shape[1:])
    return out


def _nearest(lat: np.ndarray, lon: np.ndarray, nodes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    iy = np.abs(lat[None, :] - nodes[:, 1:2]).argmin(axis=1)
    ix = np.abs(lon[None, :] - nodes[:, 0:1]).argmin(axis=1)
    return iy, ix


def _bilinear(cube: np.ndarray, lat: np.ndarray, lon: np.ndarray, nodes: np.ndarray) -> np.ndarray:
    # lat decresce nel GRIB ECMWF: si lavora sull'asse invertito.
    lat_up = lat[::-1]
    c = cube[:, ::-1, :]
    fy = np.interp(nodes[:, 1], lat_up, np.arange(len(lat_up)))
    fx = np.interp(nodes[:, 0], lon, np.arange(len(lon)))
    y0 = np.clip(np.floor(fy).astype(int), 0, len(lat_up) - 2)
    x0 = np.clip(np.floor(fx).astype(int), 0, len(lon) - 2)
    wy = fy - y0
    wx = fx - x0
    return (
        c[:, y0, x0] * (1 - wy) * (1 - wx)
        + c[:, y0 + 1, x0] * wy * (1 - wx)
        + c[:, y0, x0 + 1] * (1 - wy) * wx
        + c[:, y0 + 1, x0 + 1] * wy * wx
    )


def extract(out: Path) -> None:
    data = _load(out)
    t0 = time.perf_counter()
    cubes = _hourly(data["fields"])
    hourly_s = time.perf_counter() - t0

    fwi = _lattice(0.25, N_NODI_FWI)
    flood = _lattice(0.1, N_NODI_ALLUVIONE)

    t0 = time.perf_counter()
    iy, ix = _nearest(data["lat"], data["lon"], fwi)
    fwi_series = {k: v[:, iy, ix] for k, v in cubes.items()}
    fwi_s = time.perf_counter() - t0
    off_grid = float(
        np.max(np.abs(data["lat"][iy] - fwi[:, 1])) + np.max(np.abs(data["lon"][ix] - fwi[:, 0]))
    )

    t0 = time.perf_counter()
    flood_series = {k: _bilinear(v, data["lat"], data["lon"], flood) for k, v in cubes.items()}
    flood_s = time.perf_counter() - t0

    np.savez_compressed(
        out / "italia_orario.npz",
        lat=data["lat"],
        lon=data["lon"],
        **{f"cube_{k}": v.astype(np.float32) for k, v in cubes.items()},
    )
    report = {
        "run": data["run"].isoformat(),
        "grid_italy": [len(data["lat"]), len(data["lon"])],
        "fields_decoded": sum(len(v) for v in data["fields"].values()),
        "variables": data["meta"],
        "decode_and_crop_s": round(data["decode_s"], 3),
        "hourly_s": round(hourly_s, 3),
        "fwi_nodes": len(fwi),
        "fwi_extract_s": round(fwi_s, 4),
        "fwi_max_offgrid_deg": off_grid,
        "flood_nodes": len(flood),
        "flood_extract_s": round(flood_s, 4),
        "fwi_series_shape": list(fwi_series["tp"].shape),
        "flood_series_shape": list(flood_series["tp"].shape),
        "flood_nan": int(sum(np.isnan(v).sum() for v in flood_series.values())),
        "italy_npz_bytes": (out / "italia_orario.npz").stat().st_size,
    }
    (out / "extract.json").write_text(json.dumps(report, indent=2, default=str))
    _log(event="extract.done", **{k: v for k, v in report.items() if k != "variables"})


OM_VARS = {
    "precipitation": "tp",
    "temperature_2m": "2t",
    "dew_point_2m": "2d",
    "wind_speed_10m": "wind",
    "soil_moisture_0_to_7cm": "vsw1",
    "snow_depth": "snowdepth",
}
PUNTI = [(9.0, 44.5), (12.5, 41.75), (16.5, 40.75), (14.25, 37.5), (11.25, 46.5)]


def compare(out: Path, base_url: str) -> None:
    npz = np.load(out / "italia_orario.npz")
    lat, lon = npz["lat"], npz["lon"]
    run = datetime.fromisoformat(json.loads((out / "manifest.json").read_text())["run"])
    first = max(
        run + timedelta(hours=3),
        datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1),
    )
    last = run + timedelta(hours=72)
    rows = []
    for plon, plat in PUNTI:
        q = {
            "latitude": plat,
            "longitude": plon,
            "hourly": ",".join(OM_VARS),
            "models": "ecmwf_ifs025",
            "elevation": "nan",
            "cell_selection": "nearest",
            "wind_speed_unit": "ms",
            "timezone": "GMT",
            "start_hour": first.strftime("%Y-%m-%dT%H:%M"),
            "end_hour": last.strftime("%Y-%m-%dT%H:%M"),
        }
        url = f"{base_url}/v1/forecast?{urllib.parse.urlencode(q)}"
        with urllib.request.urlopen(url, timeout=30) as r:
            om = json.loads(r.read())
        iy = int(np.abs(lat - plat).argmin())
        ix = int(np.abs(lon - plon).argmin())
        times = [datetime.fromisoformat(t).replace(tzinfo=UTC) for t in om["hourly"]["time"]]
        h = np.array([int((t - run).total_seconds() // 3600) for t in times])
        ek = {
            "precipitation": npz["cube_tp"][h, iy, ix],
            "temperature_2m": npz["cube_2t"][h, iy, ix] - 273.15,
            "dew_point_2m": npz["cube_2d"][h, iy, ix] - 273.15,
            "wind_speed_10m": np.hypot(npz["cube_10u"][h, iy, ix], npz["cube_10v"][h, iy, ix]),
            "soil_moisture_0_to_7cm": npz["cube_vsw1"][h, iy, ix] if "cube_vsw1" in npz else None,
            # sd è in m d'acqua equivalente; Open-Meteo dà la neve in m di
            # spessore usando la densità rsn (kg/m3).
            "snow_depth": npz["cube_sd"][h, iy, ix]
            * 1000.0
            / np.maximum(npz["cube_rsn"][h, iy, ix], 1.0)
            if "cube_rsn" in npz
            else None,
        }
        on_step = (h % 3) == 0
        for var in OM_VARS:
            o = np.array([np.nan if v is None else v for v in om["hourly"][var]], dtype=float)
            e = ek[var]
            if e is None:
                rows.append({"lon": plon, "lat": plat, "var": var, "earthkit": "missing"})
                continue
            ok = ~np.isnan(o)
            d_all = np.abs(o[ok] - e[ok])
            d_step = np.abs(o[ok & on_step] - e[ok & on_step])
            rows.append(
                {
                    "lon": plon,
                    "lat": plat,
                    "var": var,
                    "n": int(ok.sum()),
                    "om_null": int((~ok).sum()),
                    "mae_hourly": round(float(d_all.mean()), 4) if d_all.size else None,
                    "max_hourly": round(float(d_all.max()), 4) if d_all.size else None,
                    "max_on_step": round(float(d_step.max()), 4) if d_step.size else None,
                    "sum_om": round(float(o[ok].sum()), 2) if var == "precipitation" else None,
                    "sum_ek": round(float(e[ok].sum()), 2) if var == "precipitation" else None,
                }
            )
    (out / "compare.json").write_text(
        json.dumps({"window": [first.isoformat(), last.isoformat()], "rows": rows}, indent=2)
    )
    for r in rows:
        _log(event="compare", **r)


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("cmd", choices=["download", "extract", "compare"])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--run", help="ISO della corsa; di default l'ultima completa a 72 h")
    p.add_argument("--openmeteo", default="http://127.0.0.1:8085")
    a = p.parse_args()
    if a.cmd == "download":
        download(a.out, a.run)
    elif a.cmd == "extract":
        extract(a.out)
    else:
        compare(a.out, a.openmeteo)


if __name__ == "__main__":
    main()
