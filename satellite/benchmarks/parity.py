"""SC-001: i modelli rendono uguale con le immagini chieste da noi al Copernicus Data Space?

Protocollo in ``docs/superpowers/plans/2026-12-27-satellite-analysis.md``, scritto prima dei
punteggi. ``plan`` sceglie le tessere e dice il costo, ``fetch`` scarica, ``score`` confronta.

    python benchmarks/parity.py plan  DATA CACHE
    python benchmarks/parity.py fetch DATA CACHE --budget 200
    python benchmarks/parity.py score DATA CACHE
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import rasterio
import zarr
from copernicus_ems.errors import EmsError
from copernicus_ems.sentinelhub import Credentials, SentinelHub

from limen_satellite import imagery, model

FOLDER: dict[model.Hazard, str] = {"flood": "flood", "wildfire": "fire"}
LABEL = {"flood": "_annotation_flood.tif", "wildfire": "_annotation_wildfire.tif"}
EVENT_CLASS = {"flood": 2, "wildfire": 1}
SAVED = {"flood": "radar only", "wildfire": "primary"}
EVENTS, TILES, MIN_SHARE = 5, 4, 0.01


def event_of(tile: str) -> str:
    return tile.split("_")[0]


def labels(root: Path, hazard: model.Hazard, tile: str) -> np.ndarray[Any, Any]:
    with rasterio.open(root / "data" / "MASK" / f"{tile}{LABEL[hazard]}") as src:
        return np.asarray(src.read(1))


def choose(root: Path, hazard: model.Hazard, turn: int) -> list[str]:
    seen = {event_of(t) for p in (root / "published").glob("*.txt") for t in p.read_text().split()}
    split = root / "split" / f"impactmesh_{FOLDER[hazard]}_test.txt"
    share: dict[str, dict[str, float]] = defaultdict(dict)
    for tile in sorted(split.read_text().split()):
        if event_of(tile) not in seen:
            hit = labels(root, hazard, tile) == EVENT_CLASS[hazard]
            share[event_of(tile)][tile] = float(hit.mean())
    largest = sorted(share, key=lambda e: -sum(share[e].values()))[
        EVENTS * (turn - 1) : EVENTS * turn
    ]
    out = []
    for event in sorted(largest):
        good = [t for t, s in share[event].items() if s >= MIN_SHARE]
        n = min(TILES, len(good))
        out += [good[round(i * (len(good) - 1) / max(n - 1, 1))] for i in range(n)]
    return out


def passes(root: Path, tile: str, modality: str) -> tuple[imagery.Grid, list[datetime]]:
    z = zarr.open_consolidated(
        str(root / "data" / modality / f"{tile}_{modality}.zarr.zip"), mode="r"
    )
    found = re.search(r'AUTHORITY\["EPSG","(\d+)"\]\]$', z["spatial_ref"].attrs["crs_wkt"])
    if found is None:
        raise ValueError(f"{tile}: no EPSG code")
    x, y = np.asarray(z["x"][...]), np.asarray(z["y"][...])
    grid = imagery.Grid(int(found.group(1)), float(x[0]) - 5, float(y[0]) + 5, len(x), len(y))
    times = [datetime.fromtimestamp(int(t) / 1e9, UTC) for t in z["time"][...]]
    return grid, times


def requests(root: Path, hazard: model.Hazard, tile: str) -> dict[str, imagery.Request]:
    grid, radar = passes(root, tile, "S1RTC")
    out = {"dem": imagery.terrain_request(grid)}
    out |= {f"s1_{i}": imagery.radar_request(grid, radar[i]) for i in range(3)}
    if model.WEIGHTS[hazard].optical:
        _, optical = passes(root, tile, "S2L2A")
        out |= {f"s2_{i}": imagery.optical_request(grid, optical[i]) for i in range(3)}
    return out


async def fetch(
    data: Path, cache: Path, budget: float, only: str | None, turn: int
) -> dict[str, Any]:
    todo = []
    for hazard, folder in FOLDER.items():
        if only not in (None, hazard):
            continue
        for tile in choose(data / folder, hazard, turn):
            for name, r in requests(data / folder, hazard, tile).items():
                path = cache / tile / f"{name}.tif"
                if not path.exists():
                    todo.append((path, r))
    cost = sum(r.pu for _, r in todo)
    if cost > budget:
        raise SystemExit(f"{cost:.0f} units needed, {budget:.0f} allowed")
    gate, failed = asyncio.Semaphore(4), []
    async with SentinelHub(Credentials.from_env()) as hub:

        async def one(path: Path, r: imagery.Request) -> None:
            async with gate:
                try:
                    body = await hub.process(r.body, pu=r.pu)
                except (EmsError, httpx.HTTPError) as exc:
                    failed.append(f"{path.parent.name}/{path.stem}: {exc}"[:300])
                    return
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(body)
            part.rename(path)

        await asyncio.gather(*(one(p, r) for p, r in todo))
        return {"requests": len(todo), "units": round(hub.pu_estimated, 1), "failed": failed}


def ours(cache: Path, hazard: model.Hazard, tile: str) -> tuple[model.Inputs, dict[str, float]]:
    """Gli ingressi del modello dalle nostre immagini, e quanta parte ne copre ciascuna."""

    def read(name: str) -> bytes:
        return (cache / tile / f"{name}.tif").read_bytes()

    dates, seen = (0, 1, 2, 2), {}
    radar = [
        imagery.read_radar(read(f"s1_{i}"), model.WEIGHTS[hazard].radar_floor) for i in range(3)
    ]
    seen |= {f"s1_{i}": float(m.mean()) for i, (_, m) in enumerate(radar)}
    s2 = None
    if model.WEIGHTS[hazard].optical:
        optical = [imagery.read_optical(read(f"s2_{i}")) for i in range(3)]
        seen |= {f"s2_{i}": float(m.mean()) for i, (_, _, m) in enumerate(optical)}
        s2 = np.stack([optical[i][0] for i in dates])
    s1 = np.stack([radar[i][0] for i in dates])
    return model.inputs(hazard, s2, s1, imagery.read_terrain(read("dem"))), seen


def bias(root: Path, cache: Path, hazard: model.Hazard, tile: str) -> dict[str, float]:
    """Differenza mediana fra le nostre immagini e quelle della misura, alla data dell'evento."""

    def theirs(m: str) -> np.ndarray[Any, Any]:
        z = zarr.open_consolidated(str(root / "data" / m / f"{tile}_{m}.zarr.zip"), mode="r")
        return np.asarray(z["bands"][2], np.float32)

    a, seen = imagery.read_radar(
        (cache / tile / "s1_2.tif").read_bytes(), model.WEIGHTS[hazard].radar_floor
    )
    b = theirs("S1RTC")
    out = {k: float(np.median((a[i] - b[i])[seen])) for i, k in enumerate(("vv", "vh"))}
    if model.WEIGHTS[hazard].optical:
        o, _, ok = imagery.read_optical((cache / tile / "s2_2.tif").read_bytes())
        out |= {f"b{i}": float(np.median((o - theirs("S2L2A"))[i][ok])) for i in (2, 8, 11)}
    return {k: round(v, 2) for k, v in out.items()}


def score(data: Path, cache: Path, device: str, only: str | None, turn: int) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for hazard, folder in FOLDER.items():
        if only not in (None, hazard):
            continue
        root = data / folder
        run = model.load(root / "model", hazard, device=device)
        rows, out = [], []
        for tile in choose(root, hazard, turn):
            try:
                x, seen = ours(cache, hazard, tile)
            except FileNotFoundError as exc:
                out.append(f"{tile}: {Path(str(exc.filename)).stem} missing")
                continue
            if min(seen.values()) < 0.5:
                out.append(f"{tile}: {min(seen, key=lambda k: seen[k])} empty")
                continue
            truth = labels(root, hazard, tile)
            event = truth == EVENT_CLASS[hazard]
            judged = event | (truth == 0)
            with np.load(root / "cache" / folder / f"{tile}.npz") as saved:
                before = np.unpackbits(saved[SAVED[hazard]]).reshape(event.shape).astype(bool)
            row: dict[str, Any] = {"tile": tile, **bias(root, cache, hazard, tile)}
            for name, found in (("ours", run(x)), ("measure", before)):
                hits, wrong = int((found & event).sum()), int((found & judged & ~event).sum())
                row[name] = [hits, int(event.sum()) - hits, wrong]
            rows.append(row)

        def csi(name: str, part: list[dict[str, Any]]) -> float:
            total = np.sum([r[name] for r in part], axis=0)
            return round(float(total[0] / max(total.sum(), 1)), 3)

        events = sorted({event_of(r["tile"]) for r in rows})
        a, b = csi("ours", rows), csi("measure", rows)
        report[hazard] = {
            "verdict": "inconclusive"
            if len(events) < EVENTS
            else ("pass" if a >= b - 0.05 else "fail"),
            "csi": {"ours": a, "measure": b},
            "events": {
                e: {
                    n: csi(n, [r for r in rows if event_of(r["tile"]) == e])
                    for n in ("ours", "measure")
                }
                for e in events
            },
            "left out": out,
            "tiles": rows,
        }
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=("plan", "fetch", "score"))
    ap.add_argument("data", type=Path)
    ap.add_argument("cache", type=Path)
    ap.add_argument("--budget", type=float, default=0)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--hazard", choices=tuple(FOLDER), help="only this one")
    ap.add_argument("--round", type=int, default=1, help="1: the five largest events, 2: the next")
    args = ap.parse_args()
    if args.command == "plan":
        out: dict[str, Any] = {}
        for hazard, folder in FOLDER.items():
            tiles = choose(args.data / folder, hazard, args.round)
            cost = sum(
                r.pu for t in tiles for r in requests(args.data / folder, hazard, t).values()
            )
            out[hazard] = {"tiles": tiles, "units": round(cost, 1)}
    elif args.command == "fetch":
        out = asyncio.run(fetch(args.data, args.cache, args.budget, args.hazard, args.round))
    else:
        out = score(args.data, args.cache, args.device, args.hazard, args.round)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
