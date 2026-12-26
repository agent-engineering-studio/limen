"""``limen hrl-compare`` — HRL 2021 e 2024 a confronto, e con ISPRA (#1060).

Legge i campioni di ``limen hrl-samples`` e i perimetri dei comuni; scrive un
report e gli snapshot per cella da 1 km. Sola misura: nessun dato della mappa
cambia. ``LIMEN_HRL_ISPRA`` è il CSV del suolo consumato per comune
(``istat_code,ha_2021,ha_2024,pct_2025,ha_2025``); senza, quel confronto manca.
"""

from __future__ import annotations

import csv
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np

from limen.cli.weather_skill import reports_dir
from limen.config.percorsi import radice_dati
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import acquire, lifespan_pool
from limen.integrations.imperviousness import compare
from limen.integrations.imperviousness.research import (
    ProductMetadata,
    snapshot,
    write_snapshot,
)
from limen.integrations.wekeo import LICENSE

log = get_logger(__name__)

ISPRA_ENV = "LIMEN_HRL_ISPRA"
#: Fissata nel piano prima della misura.
MIN_COVERAGE = 0.8
TILES = {"milano": "E42N24", "bologna": "E44N23", "daunia": "E47N20"}
# (id, prodotto, da, a, codifica, primo giorno pubblico certo, DOI). L'annuncio
# pubblico è successivo al file: per un replay è la data prudente.
PRODUCTS: dict[str, tuple[str, Any, int, int, Any, date, str]] = {
    "imd_2021": (
        "CLMS_HRLNVLCC_IMD_S2021_R100m_{}_03035_V01_R02",
        "density",
        2021,
        2021,
        "percent",
        date(2025, 9, 19),
        "https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/imperviousness-density-2021",
    ),
    "imd_2024": (
        "CLMS_NVLCC_IMD_S2024_R100m_{}_03035_V01_R01",
        "density",
        2024,
        2024,
        "percent",
        date(2026, 6, 11),
        "https://doi.org/10.2909/982010c7-1efa-441f-a758-7ecb20bdaac4",
    ),
    "imdc": (
        "CLMS_NVLCC_IMDC_C2021-2024_R100m_{}_03035_V01_R01",
        "physical_change",
        2021,
        2024,
        "offset201",
        date(2026, 6, 11),
        "https://doi.org/10.2909/903ca546-46ff-4452-8ea1-61b5480c2730",
    ),
    "imdcs": (
        "CLMS_NVLCC_IMDCS_C2021-2024_R100m_{}_03035_V01_R01",
        "technical_change",
        2021,
        2024,
        "offset201",
        date(2026, 6, 11),
        "https://land.copernicus.eu/en/products/high-resolution-layer-imperviousness/imperviousness-change-2021-2024",
    ),
}
FINE = "CLMS_NVLCC_IMD_S2024_R10m_{}_03035_V01_R01"
CONFIDENCE = "CLMS_NVLCC_IMDCL_S2024_R10m_{}_03035_V01_R01"


def _path(folder: Path, product_id: str) -> Path:
    return folder / product_id / f"{product_id}.tif"


def _retrieved(folder: Path, product_id: str) -> date:
    manifest = json.loads((folder / product_id / "manifest.json").read_text(encoding="utf-8"))
    return datetime.fromisoformat(manifest["retrieved_at"]).date()


def tile_report(folder: Path, tile: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """I numeri di una tessera, e le griglie a 100 m che servono ai comuni."""
    native = {}
    for key, (name, _, _, _, encoding, _, _) in PRODUCTS.items():
        native[key] = compare.read(_path(folder, name.format(tile)), encoding)
    km = {k: compare.block_mean(v[0], 10, MIN_COVERAGE) for k, v in native.items()}
    fine, _, _ = compare.read(_path(folder, FINE.format(tile)), "percent")
    confidence, _, _ = compare.read(_path(folder, CONFIDENCE.format(tile)), "percent")
    sealed = np.isfinite(fine) & (fine > 0) & np.isfinite(confidence)
    change = km["imdc"][np.isfinite(km["imdc"])]
    report = {
        "cells": int(km["imd_2024"].size),
        "cells_measured": int(np.isfinite(km["imd_2024"]).sum()),
        "cells_sealed": int((km["imd_2024"] > 0).sum()),
        "fine_vs_100m": compare.agreement(
            km["imd_2024"], compare.block_mean(fine, 100, MIN_COVERAGE)
        ),
        "status_2021_2024": compare.agreement(km["imd_2021"], km["imd_2024"]),
        "physical_change_mean": round(float(change.mean()), 3),
        "technical_change_mean": round(float(np.nanmean(km["imdcs"])), 3),
        "cells_growth_1pt": int((change >= 1).sum()),
        "cells_decrease_1pt": int((change <= -1).sum()),
        "status_minus_changes": compare.agreement(
            km["imdc"] + km["imdcs"], km["imd_2024"] - km["imd_2021"]
        ),
        "confidence_sealed_mean": round(float(confidence[sealed].mean()), 1),
        "confidence_sealed_below_70": round(float((confidence[sealed] < 70).mean()), 3),
    }
    return report, native


def write_snapshots(folder: Path, tile: str) -> list[str]:
    out = []
    for name, product, start, end, encoding, release, source in PRODUCTS.values():
        product_id = name.format(tile)
        metadata = ProductMetadata(
            product=product,
            reference_start=start,
            reference_end=end,
            version=product_id.split("_03035_")[1],
            release_date=release,
            source=source,
            license=LICENSE,
            encoding=encoding,
            retrieval_date=_retrieved(folder, product_id),
        )
        target = folder / product_id / "snapshot_1km.json"
        write_snapshot(
            target, snapshot(_path(folder, product_id), metadata, min_coverage=MIN_COVERAGE)
        )
        out.append(str(target))
    return out


def read_ispra(path: Path) -> dict[str, dict[str, float]]:
    with path.open(encoding="utf-8", newline="") as f:
        return {
            r["istat_code"]: {k: float(v) for k, v in r.items() if k != "istat_code"}
            for r in csv.DictReader(f)
        }


def ispra_share(row: dict[str, float], year: int) -> float:
    """ISPRA dà la quota del 2025: quella di ``year`` sta agli ettari come nel 2025."""
    return row["pct_2025"] * row[f"ha_{year}"] / row["ha_2025"]


def comuni_report(
    native: dict[str, Any], comuni: dict[str, tuple[str, Any]], ispra: dict[str, dict[str, float]]
) -> dict[str, Any]:
    areas = {code: geom for code, (_, geom) in comuni.items()}
    means = {}
    for year in (2021, 2024):
        values, transform, extent = native[f"imd_{year}"]
        means[year] = compare.area_means(values, transform, extent, areas)
    codes = sorted(set(means[2021]) & set(means[2024]) & {c for c in ispra if ispra[c]["ha_2025"]})
    out: dict[str, Any] = {"comuni": len(codes)}
    for year in (2021, 2024):
        hrl = [means[year][c] for c in codes]
        reference = [ispra_share(ispra[c], year) for c in codes]
        out[str(year)] = {
            "spearman": compare.rank_correlation(reference, hrl),
            "mean_ispra": round(float(np.mean(reference)), 2) if codes else None,
            "mean_hrl": round(float(np.mean(hrl)), 2) if codes else None,
        }
    out["examples"] = [
        {
            "comune": comuni[c][0],
            "ispra_2024": round(ispra_share(ispra[c], 2024), 1),
            "hrl_2021": round(means[2021][c], 1),
            "hrl_2024": round(means[2024][c], 1),
        }
        for c in sorted(codes, key=lambda c: -ispra_share(ispra[c], 2024))[:3]
    ]
    return out


async def _comuni() -> dict[str, tuple[str, Any]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT istat_code, name, ST_Transform(geom, 3035) AS geom FROM comuni"
        )
    return {r["istat_code"]: (r["name"], r["geom"]) for r in rows}


def markdown(doc: dict[str, Any]) -> str:
    lines = [
        "# HRL Imperviousness 2021 e 2024 sui campioni (#1060)",
        "",
        "Sola misura: nessun dato della mappa cambia. Quote in percentuale della cella",
        f"da 1 km, copertura minima {doc['min_coverage']}, variazioni in punti percentuali.",
        "",
        "| Tessera | Celle misurate | 2021 | 2024 | Differenza | Di cui fisica | Di cui tecnica "
        "| 10 m contro 100 m, scarto medio |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for zone, t in doc["tiles"].items():
        s = t["status_2021_2024"]
        lines.append(
            f"| {zone} | {t['cells_measured']}/{t['cells']} | {s['mean_a']} | {s['mean_b']} "
            f"| {s['bias']:+} | {t['physical_change_mean']:+} | {t['technical_change_mean']:+} "
            f"| {t['fine_vs_100m']['mae']} |"
        )
    lines += [
        "",
        "| Tessera | Celle cresciute di almeno 1 punto | Celle calate | Affidabilità media del "
        "suolo sigillato | Quota sotto 70 |",
        "|---|---|---|---|---|",
    ]
    for zone, t in doc["tiles"].items():
        lines.append(
            f"| {zone} | {t['cells_growth_1pt']} | {t['cells_decrease_1pt']} "
            f"| {t['confidence_sealed_mean']} | {t['confidence_sealed_below_70']} |"
        )
    if doc["ispra"]:
        lines += [
            "",
            "## Confronto con ISPRA per comune",
            "",
            "Il suolo consumato ISPRA conta anche cantieri, cave e sterrati: ci si aspetta lo",
            "stesso ordine fra comuni, non lo stesso valore.",
            "",
            "| Tessera | Comuni interi | Ordine 2021 (Spearman) | Ordine 2024 | ISPRA 2024 | "
            "HRL 2024 |",
            "|---|---|---|---|---|---|",
        ]
        for zone, i in doc["ispra"].items():
            y = i["2024"]
            lines.append(
                f"| {zone} | {i['comuni']} | {i['2021']['spearman']} | {y['spearman']} "
                f"| {y['mean_ispra']} | {y['mean_hrl']} |"
            )
        lines += ["", "| Comune | ISPRA 2024 | HRL 2021 | HRL 2024 |", "|---|---|---|---|"]
        for i in doc["ispra"].values():
            for e in i["examples"]:
                lines.append(
                    f"| {e['comune']} | {e['ispra_2024']} | {e['hrl_2021']} | {e['hrl_2024']} |"
                )
    return "\n".join(lines) + "\n"


async def run() -> int:
    folder = radice_dati() / "research" / "hrl"
    source = os.environ.get(ISPRA_ENV, "")
    ispra = read_ispra(Path(source)) if source else {}
    comuni: dict[str, tuple[str, Any]] = {}
    if ispra:
        async with lifespan_pool(get_settings().db):
            comuni = await _comuni()
    doc: dict[str, Any] = {"min_coverage": MIN_COVERAGE, "tiles": {}, "ispra": {}}
    for zone, tile in TILES.items():
        try:
            doc["tiles"][zone], native = tile_report(folder, tile)
            write_snapshots(folder, tile)
        except (OSError, ValueError) as exc:
            log.error("hrl_compare.failed", zone=zone, error=str(exc)[:300])
            return 1
        if ispra:
            doc["ispra"][zone] = comuni_report(native, comuni, ispra)
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"hrl_compare_{datetime.now(UTC):%Y%m%dT%H%MZ}"
    stem.with_suffix(".json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown(doc), encoding="utf-8")
    log.info("hrl_compare.done", report=str(stem.with_suffix(".md")))
    return 0


__all__ = ["run"]
