"""Immutable HRL research snapshots for #1060 (never reads or writes the DB).

A source raster must be an official, already downloaded CLMS product. This
module does not treat an ImageServer's nearest-neighbour export as a native
aggregated 100 m product. Grid coordinates in the output are EPSG:3035.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import numpy as np
import rasterio
from imageserver_export import valid_mask
from numpy.typing import NDArray
from rasterio.windows import Window

Product = Literal["density", "physical_change", "technical_change"]
Encoding = Literal["percent", "signed", "offset201"]


@dataclass(frozen=True)
class ProductMetadata:
    product: Product
    reference_start: int
    reference_end: int
    version: str
    release_date: date
    source: str
    license: str
    encoding: Encoding
    retrieval_date: date | None = None

    def validate(self) -> None:
        if self.product not in ("density", "physical_change", "technical_change"):
            raise ValueError("unknown product")
        if self.product == "density":
            if self.reference_start != self.reference_end or self.encoding != "percent":
                raise ValueError("density requires one year and percent encoding")
        elif self.reference_start >= self.reference_end or self.encoding not in (
            "signed",
            "offset201",
        ):
            raise ValueError("change requires two years and explicit change encoding")
        if self.release_date.year <= self.reference_end:
            raise ValueError("release date must follow the reference year")
        # Earliest public announcement, not proof of the particular version.
        lower_bounds = {2021: date(2025, 9, 19), 2024: date(2026, 6, 11)}
        if (
            self.reference_end in lower_bounds
            and self.release_date < lower_bounds[self.reference_end]
        ):
            raise ValueError("release precedes the public product announcement")
        if self.retrieval_date is not None and self.retrieval_date < self.release_date:
            raise ValueError("retrieval precedes release")
        parsed = urlsplit(self.source)
        if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.username:
            raise ValueError("provide a public product/DOI URL without credentials or query")
        if not self.version.strip() or not self.license.strip():
            raise ValueError("version and license are required")

    def available_as_of(self, day: date) -> bool:
        """Release is a necessary, not sufficient, condition of historical availability."""
        return self.release_date <= day


def decode(values: NDArray[Any], encoding: Encoding) -> NDArray[np.float64]:
    """Decode percentages or signed percentage point changes; unknown is NaN."""
    a = values.astype(np.float64)
    if encoding == "percent":
        return np.asarray(
            np.where(valid_mask(a, valid_range=(0, 100), nodata=None), a, np.nan),
            dtype=np.float64,
        )
    if encoding == "signed":
        return np.asarray(np.where((a >= -100) & (a <= 100), a, np.nan), dtype=np.float64)
    if encoding == "offset201":
        # CLMS offset coding: 0..200 maps to -100..+100; 201 unchanged unsealed.
        return np.asarray(
            np.where(a == 201, 0, np.where((a >= 0) & (a <= 200), a - 100, np.nan)),
            dtype=np.float64,
        )
    raise ValueError("unknown encoding")


def sha256_file(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def snapshot(
    path: Path,
    metadata: ProductMetadata,
    *,
    cell_size_m: int = 1000,
    min_coverage: float,
    cutoff: date | None = None,
) -> dict[str, Any]:
    """Aggregate a small aligned LAEA raster; preserve missing and partial coverage.

    Coverage uses the entire grid cell, including sea or absent raster. It is
    not terrestrial coverage: incomplete coastal cells may be excluded
    conservatively. No invented runoff or slope geometry is calculated here.
    """
    metadata.validate()
    if cutoff is not None and not metadata.available_as_of(cutoff):
        raise ValueError("product release is newer than replay cutoff")
    if not 0 < min_coverage <= 1 or cell_size_m <= 0:
        raise ValueError("invalid cell size or coverage")
    checksum = sha256_file(path)
    rows: list[dict[str, Any]] = []
    with rasterio.open(path) as src:
        t = src.transform
        res = t.a
        if (
            src.crs is None
            or src.crs.to_epsg() != 3035
            or src.count != 1
            or res <= 0
            or t.e != -res
            or t.b != 0
            or t.d != 0
            or not math.isclose(cell_size_m / res, round(cell_size_m / res))
            or not math.isclose(t.c / cell_size_m, round(t.c / cell_size_m))
            or not math.isclose(t.f / cell_size_m, round(t.f / cell_size_m))
        ):
            raise ValueError("expected a single-band, square, aligned EPSG:3035 raster")
        allowed = (10, 100) if metadata.product == "density" else (20, 100)
        if res not in allowed:
            raise ValueError("unexpected resolution for this product")
        if metadata.encoding == "signed" and src.dtypes[0].startswith("uint"):
            raise ValueError("signed change encoding requires a signed raster")
        factor = round(cell_size_m / res)
        nrows, ncols = math.ceil(src.height / factor), math.ceil(src.width / factor)
        if nrows * ncols > 10000:
            raise ValueError("pilot exceeds 10000 output cells; split into versioned tiles")
        for row in range(nrows):
            for col in range(ncols):
                window = Window(
                    col * factor,
                    row * factor,
                    min(factor, src.width - col * factor),
                    min(factor, src.height - row * factor),
                )
                band = src.read(1, window=window, masked=True)
                decoded = decode(np.asarray(band.data), metadata.encoding)
                decoded[np.ma.getmaskarray(band)] = np.nan
                valid = np.isfinite(decoded)
                n = int(valid.sum())
                coverage = n / factor**2
                mean = float(decoded[valid].mean()) if n else None
                eligible = mean is not None and coverage >= min_coverage
                rows.append(
                    {
                        "x_min": t.c + col * cell_size_m,
                        "y_min": t.f - (row + 1) * cell_size_m,
                        "mean": mean,
                        "valid_fraction": coverage,
                        "eligible": eligible,
                        "status": "AVAILABLE" if eligible else "INCONCLUSIVE",
                    }
                )
    if sha256_file(path) != checksum:
        raise ValueError("source changed during aggregation")
    return {
        "schema_version": 1,
        "manifest": {
            **asdict(metadata),
            "release_date": metadata.release_date.isoformat(),
            "retrieval_date": metadata.retrieval_date.isoformat()
            if metadata.retrieval_date
            else None,
            "provenance_status": "operator_asserted_not_independently_verified",
            "sha256": checksum,
            "raster_resolution_m": res,
            "crs": "EPSG:3035",
            "cell_size_m": cell_size_m,
            "coverage_denominator": "whole_grid_cell",
            "min_coverage": min_coverage,
            "unit": "percent" if metadata.product == "density" else "percentage_points",
            "cutoff": cutoff.isoformat() if cutoff else None,
            "status": "AVAILABLE" if any(r["eligible"] for r in rows) else "INCONCLUSIVE",
        },
        "cells": rows,
    }


def write_snapshot(output: Path, artifact: dict[str, Any]) -> None:
    """Write all or nothing, refuse a replacement, permit identical retries."""
    content = json.dumps(artifact, sort_keys=True, allow_nan=False, indent=2) + "\n"
    if output.exists():
        if output.read_text(encoding="utf-8") != content:
            raise FileExistsError("snapshot exists with different content")
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=output.parent, delete=False
    ) as file:
        temp = Path(file.name)
        file.write(content)
    try:
        try:
            os.link(temp, output)
        except FileExistsError:
            if output.read_text(encoding="utf-8") != content:
                raise
    finally:
        temp.unlink()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raster", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--product", choices=("density", "physical_change", "technical_change"), required=True
    )
    p.add_argument("--reference-start", type=int, required=True)
    p.add_argument("--reference-end", type=int, required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--release-date", type=date.fromisoformat, required=True)
    p.add_argument("--retrieval-date", type=date.fromisoformat, required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--license", required=True)
    p.add_argument("--encoding", choices=("percent", "signed", "offset201"), required=True)
    p.add_argument("--min-coverage", type=float, required=True)
    p.add_argument("--cutoff", type=date.fromisoformat)
    args = p.parse_args()
    metadata = ProductMetadata(
        args.product,
        args.reference_start,
        args.reference_end,
        args.version,
        args.release_date,
        args.source,
        args.license,
        args.encoding,
        args.retrieval_date,
    )
    write_snapshot(
        args.output,
        snapshot(args.raster, metadata, min_coverage=args.min_coverage, cutoff=args.cutoff),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
