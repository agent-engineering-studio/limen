"""``limen soil-landslides`` — il suolo sigillato aiuta a dire dove frana? (#1061)

Sola misura, con le regole fissate in ``docs/misure/protocollo-hrl-frane-1061.md``
prima di vedere i risultati: FR del laboratorio con e senza il suolo sigillato,
per regione, contro IFFI e contro le frane datate. Legge il database e i raster già
scaricati; non scrive celle, punteggi o soglie.

* ``LIMEN_IMPERVIOUSNESS_RASTER`` — la mappa 2024 nazionale (default sotto ``DATA_ROOT``);
* ``LIMEN_SOIL_AOI`` — una o più regioni separate da virgola (default: tutte);
* ``LIMEN_REPORTS_DIR`` — dove scrivere report e metriche.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from limen_core.susceptibility import SpatialCV, bins, block_bootstrap
from numpy.typing import NDArray

from limen.cli import hrl_compare, provenienza
from limen.cli.susceptibility_lab import to_cells
from limen.cli.susceptibility_soil import (
    EDGES,
    comparison,
    cross_validate,
    in_stratum,
    soil_class,
)
from limen.cli.weather_skill import reports_dir
from limen.config.percorsi import radice_dati
from limen.core import susceptibility_lab as lab
from limen.core.logging import get_logger
from limen.data.db import acquire, lifespan_pool
from limen.data.repos import susceptibility_lab_repo
from limen.data.repos.aoi_repo import list_aoi_ids
from limen.data.repos.catalogo_verita_repo import landslide_overlay, overlaid
from limen.integrations.imperviousness import compare
from limen.integrations.imperviousness.fetch import DEST_2024
from limen.integrations.imperviousness.sync_job import IMPERVIOUSNESS_RASTER_ENV

log = get_logger(__name__)

AOI_ENV = "LIMEN_SOIL_AOI"
# Il protocollo, fissato prima della misura.
MIN_COVERAGE = 0.8
MIN_CASES = 100
MIN_BLOCKS = 30
MIN_GAIN = 0.01
GO_SHARE = 2 / 3
MIN_REGIONS = 10
AREA_SHARE = 0.20
#: Solo per la tabella descrittiva, aggiunta dopo la misura.
FLAT_DEG = 5.0
DATED_SOURCES = ("franeitalia", "IR", "NR")
TRUTHS = {"iffi": "IFFI", "dated": "Frane datate"}
_WORKERS = 5

Box = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class Region:
    aoi: str
    cells: list[lab.LabCell]
    boxes: dict[str, Box]
    dated: frozenset[str]
    #: Frane datate usate, per fonte.
    sources: dict[str, int]


def zonal(
    values: NDArray[np.float64], transform: Any, boxes: Mapping[str, Box]
) -> dict[str, tuple[float, float]]:
    """Media e quota valida per cella, sui pixel col centro nel riquadro EPSG:3035.

    Le celle sono quadrati paralleli agli assi, quindi bastano somme cumulate. Un
    pixel fuori dal raster conta come non valido: non abbassa la media, la copertura sì.
    """
    valid = np.isfinite(values)

    def cumulated(a: NDArray[Any]) -> NDArray[np.float64]:
        return np.asarray(
            np.pad(a.astype(np.float64), ((1, 0), (1, 0))).cumsum(0).cumsum(1), dtype=np.float64
        )

    total, count = cumulated(np.where(valid, values, 0.0)), cumulated(valid)
    rows, cols = values.shape
    out = {}
    for key, (x0, y0, x1, y1) in boxes.items():
        c0, c1 = (round((x - transform.c) / transform.a) for x in (x0, x1))
        r0, r1 = (round((y - transform.f) / transform.e) for y in (y1, y0))
        expected = (r1 - r0) * (c1 - c0)
        r0, r1 = (min(max(r, 0), rows) for r in (r0, r1))
        c0, c1 = (min(max(c, 0), cols) for c in (c0, c1))

        def window(a: NDArray[np.float64], r: tuple[int, int], c: tuple[int, int]) -> float:
            return float(a[r[1], c[1]] - a[r[0], c[1]] - a[r[1], c[0]] + a[r[0], c[0]])

        n = window(count, (r0, r1), (c0, c1)) if r1 > r0 and c1 > c0 else 0.0
        if n > 0 and expected > 0:
            out[key] = (window(total, (r0, r1), (c0, c1)) / n, n / expected)
    return out


def with_soil(
    cells: Sequence[lab.LabCell], soil: Mapping[str, Mapping[str, tuple[float, float]]]
) -> list[lab.LabCell]:
    """Le celle coperte da tutti i prodotti di ``soil``: nessun modello ne ha di più."""
    out = []
    for c in cells:
        got = {field: per_cell.get(c.cell_id) for field, per_cell in soil.items()}
        values = {f: v[0] for f, v in got.items() if v is not None and v[1] >= MIN_COVERAGE}
        if len(values) == len(soil):
            extra = {f"hrl_{f}": v for f, v in values.items()}
            out.append(replace(c, values={**c.values, **extra}))
    return out


def _pair(
    cells: Sequence[lab.LabCell],
    cfg: lab.LabConfig,
    base: Mapping[str, Callable[[lab.LabCell], str | None]],
) -> tuple[SpatialCV, SpatialCV]:
    """Il modello ``base`` e lo stesso con la densità, sugli stessi fold."""
    with_density = {**base, "density": soil_class("density")}
    return cross_validate(cells, cfg, base), cross_validate(cells, cfg, with_density)


def _gain(
    cells: Sequence[lab.LabCell],
    cfg: lab.LabConfig,
    base: Mapping[str, Callable[[lab.LabCell], str | None]],
    *,
    strata: bool,
) -> dict[str, Any]:
    """AUC di ``base`` e quanto cambia aggiungendo la densità."""
    before, after = _pair(cells, cfg, base)

    def delta(where: Callable[[int], bool] | None = None) -> dict[str, Any]:
        b = block_bootstrap(
            after,
            versus=before,
            where=where,
            resamples=cfg.bootstrap.resamples,
            level=cfg.bootstrap.level,
            seed=cfg.bootstrap.seed,
        )
        return {"gain": b.auc, "low": b.low, "high": b.high, "blocks": b.blocks, "cases": b.cases}

    labels = [c.landslide for c in cells]
    out = delta()
    for name, cv in (("base", before), ("density", after)):
        curve = lab.rate_curve([h.score for h in cv.held_out], labels)
        out[f"auc_{name}"] = cv.pooled_auc
        out[f"recall_{name}"] = lab.capture_at(curve, AREA_SHARE)
    if strata:
        present = {c.stratum for c in cells if c.landslide}
        out["strata"] = {s: delta(in_stratum(cells, s)) for s in lab.STRATA if s in present}
    return out


def measure(region: Region, soil: Mapping[str, tuple[float, float]], truth: str) -> dict[str, Any]:
    """Una regione contro una verità; ``evaluated`` dice se basta per la decisione."""
    cfg = lab.config()
    cells = with_soil(region.cells, {"density": soil})
    if truth == "dated":
        cells = [replace(c, landslide=c.cell_id in region.dated) for c in cells]
    cases = sum(c.landslide for c in cells)
    if cases < MIN_CASES or cases == len(cells):
        return {"cases": cases, "covered": len(cells), "evaluated": False}
    factors = lab.fr_factors(cfg.fr)
    out = _gain(cells, cfg, factors, strata=truth == "iffi")
    before, after = _pair(cells, cfg, {k: v for k, v in factors.items() if k != "landuse"})
    a, b = before.pooled_auc, after.pooled_auc
    out["gain_without_landuse"] = None if a is None or b is None else b - a
    out["covered"] = len(cells)
    out["evaluated"] = out["gain"] is not None and out["blocks"] >= MIN_BLOCKS
    return out


def context(
    regions: Sequence[Region], soils: Sequence[Mapping[str, tuple[float, float]]]
) -> list[dict[str, Any]]:
    """Quota di celle franose per pendenza e suolo sigillato. Descrittiva, non decide."""
    classify = soil_class("density")
    counts: dict[tuple[bool, str], list[int]] = {}
    for region, soil in zip(regions, soils, strict=True):
        for c in with_soil(region.cells, {"density": soil}):
            slope, sealed = c.values.get("slope_deg"), classify(c)
            if not isinstance(slope, float) or sealed is None:
                continue
            n = counts.setdefault((slope >= FLAT_DEG, sealed), [0, 0, 0])
            n[0] += 1
            n[1] += c.landslide
            n[2] += c.cell_id in region.dated
    # In ordine di quota sigillata, non alfabetico.
    of = bins(EDGES["density"])
    order = [of(v) for v in (0.0, *EDGES["density"])]
    return [
        {"steep": steep, "sealed": sealed, "cells": n, "iffi": iffi, "dated": dated}
        for (steep, sealed), (n, iffi, dated) in sorted(
            counts.items(), key=lambda kv: (kv[0][0], order.index(kv[0][1]))
        )
    ]


def outcome(result: Mapping[str, Any]) -> str | None:
    """``benefit``, ``worse`` o ``none``; ``None`` se la regione non è valutata."""
    if not result.get("evaluated"):
        return None
    if result["high"] < 0:
        return "worse"
    return "benefit" if result["gain"] >= MIN_GAIN and result["low"] > 0 else "none"


def verdict(regions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """La decisione del protocollo sulle due verità insieme."""
    counts: dict[str, dict[str, int]] = {}
    met = {}
    for truth in TRUTHS:
        seen = [o for r in regions if (o := outcome(r[truth])) is not None]
        counts[truth] = {
            "evaluated": len(seen),
            **{k: seen.count(k) for k in ("benefit", "none", "worse")},
        }
        met[truth] = bool(seen) and seen.count("benefit") >= GO_SHARE * len(seen)
        met[truth] = met[truth] and "worse" not in seen
    enough = {t: counts[t]["evaluated"] >= MIN_REGIONS for t in TRUTHS}
    if any(enough[t] and not met[t] for t in TRUTHS):
        decision = "NO-GO"
    elif all(enough[t] and met[t] for t in TRUTHS):
        decision = "GO"
    else:
        decision = "INCONCLUSIVE"
    return {"static": decision, "temporal": "INCONCLUSIVE", "counts": counts}


_DATED_SQL = """
SELECT g.id, e.source, count(*) AS n
  FROM grid_cells g JOIN landslide_events e ON ST_Intersects(g.geom, e.geom)
 WHERE g.aoi_id = $1 AND e.geographic_accuracy IN ('P0', 'P1') AND e.source = ANY($2::text[])
 GROUP BY g.id, e.source
"""


async def load(aoi: str) -> Region:
    rows = await susceptibility_lab_repo.cells(aoi)
    sql, extra = overlaid(_DATED_SQL, await landslide_overlay(), 3)
    async with acquire() as conn:
        boxes = await conn.fetch(
            "SELECT id, ST_XMin(g) AS x0, ST_YMin(g) AS y0, ST_XMax(g) AS x1, ST_YMax(g) AS y1 "
            "FROM (SELECT id, ST_Transform(geom, 3035) AS g FROM grid_cells WHERE aoi_id = $1) t",
            aoi,
        )
        dated = await conn.fetch(sql, aoi, list(DATED_SOURCES), *extra)
    return Region(
        aoi,
        to_cells(rows),
        {str(r["id"]): (r["x0"], r["y0"], r["x1"], r["y1"]) for r in boxes},
        frozenset(str(r["id"]) for r in dated),
        {s: sum(r["n"] for r in dated if r["source"] == s) for s in DATED_SOURCES},
    )


def _tile_soil(
    folder: Path, tile: str, boxes: Mapping[str, Box]
) -> dict[str, dict[str, tuple[float, float]]]:
    out = {}
    for field, key in (("density", "imd_2024"), ("change", "imdc")):
        name, _, _, _, encoding, _, _ = hrl_compare.PRODUCTS[key]
        path = hrl_compare.sample_path(folder, name.format(tile))
        values, transform, _ = compare.read(path, encoding)
        scale = 100.0 if field == "density" else 1.0
        out[field] = zonal(values / scale, transform, boxes)
    return out


def _f(value: float | None, digits: int = 3) -> str:
    return "n.d." if value is None else f"{value:.{digits}f}"


def _signed(value: float | None) -> str:
    return "n.d." if value is None else f"{value:+.3f}"


_OUTCOME_IT = {"benefit": "beneficio", "none": "nessuno", "worse": "peggiora", None: "non valutata"}


def markdown(doc: Mapping[str, Any]) -> str:
    v = doc["verdict"]
    lines = [
        "# Suolo sigillato e frane: aiuta a dire dove? (#1061)",
        "",
        "Regole fissate prima dei risultati in",
        "[protocollo-hrl-frane-1061.md](protocollo-hrl-frane-1061.md). Sola misura: nessun",
        "punteggio, soglia o allerta cambia.",
        "",
        f"**Dove (statico): {v['static']}. Quando (temporale): {v['temporal']}.**",
        "",
    ]
    for truth, label in TRUTHS.items():
        c = v["counts"][truth]
        lines += [
            f"## Verità: {label}",
            "",
            f"Regioni valutate {c['evaluated']}: beneficio in {c['benefit']}, nessuno in "
            f"{c['none']}, peggioramento in {c['worse']}.",
            "",
            "| Regione | Celle franose | AUC senza | AUC con | Differenza | Intervallo 95 % "
            "| Frane prese nel 20 % di area: senza | con | Esito | Differenza senza CORINE |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in doc["regions"]:
            t = r[truth]
            if "gain" not in t:
                dash = "| - " * 8
                lines.append(f"| {r['aoi']} | {t['cases']} {dash}|")
                continue
            lines.append(
                f"| {r['aoi']} | {t['cases']} | {_f(t['auc_base'])} | {_f(t['auc_density'])} "
                f"| {_signed(t['gain'])} | {_signed(t['low'])} … {_signed(t['high'])} "
                f"| {_f(t['recall_base'])} | {_f(t['recall_density'])} "
                f"| {_OUTCOME_IT[outcome(t)]} | {_signed(t['gain_without_landuse'])} |"
            )
        lines.append("")
    lines += [
        "## IFFI, per affidabilità dell'inventario",
        "",
        "| Regione | Inventario denso | Inventario scarso |",
        "|---|---|---|",
    ]
    for r in doc["regions"]:
        strata = r["iffi"].get("strata")
        if strata:
            cells = [_signed(strata[s]["gain"]) if s in strata else "-" for s in ("dense", "thin")]
            lines.append(f"| {r['aoi']} | {cells[0]} | {cells[1]} |")
    lines += [
        "",
        "## Tre tessere, con la variazione fisica 2021-2024 (IFFI)",
        "",
        "Differenza di AUC dal FR di base, con l'intervallo al 95 %.",
        "",
        "| Tessera | Celle | Franose | + densità | + variazione | + entrambe |",
        "|---|---|---|---|---|---|",
    ]
    for zone, t in doc["tiles"].items():
        models = t["comparison"]["models"]
        cells = []
        for name in ("fr_density", "fr_change", "fr_both"):
            d = models[name]["minus_fr_base"] if name in models else None
            cells.append(
                "n.d."
                if d is None
                else f"{_signed(d['value'])} ({_signed(d['low'])} … {_signed(d['high'])})"
            )
        lines.append(f"| {zone} | {t['cells']} | {t['cases']} | {' | '.join(cells)} |")
    lines += [
        "",
        "## Dove stanno le frane, per pendenza e suolo sigillato",
        "",
        "Tabella aggiunta dopo aver visto i risultati: descrive, non decide. Quota di celle con",
        f"almeno una frana; «pianura» è una pendenza media sotto {FLAT_DEG:.0f}°.",
        "",
        "| Terreno | Quota sigillata | Celle | Frane datate | IFFI |",
        "|---|---|---|---|---|",
    ]
    for k in doc["context"]:
        lines.append(
            f"| {'pendio' if k['steep'] else 'pianura'} | {k['sealed']} | {k['cells']} "
            f"| {k['dated'] / k['cells']:.2%} | {k['iffi'] / k['cells']:.1%} |"
        )
    total = sum(r["cells"] for r in doc["regions"])
    covered = sum(r["iffi"]["covered"] for r in doc["regions"])
    used = ", ".join(f"{s} {n}" for s, n in doc["dated_sources"].items())
    lines += [
        "",
        "## Limiti",
        "",
        f"- Celle {total}: {total - covered} escluse per tutti i modelli perché la mappa ne copre",
        f"  meno dell'{MIN_COVERAGE:.0%}. Frane datate usate, per fonte: {used}.",
        f"- Dove la AUC di partenza supera {1 - MIN_GAIN:.2f} il beneficio minimo è impossibile.",
        "- IFFI e le frane datate si censiscono di più vicino a case e strade: un guadagno può",
        "  misurare dove si guarda, non dove frana.",
        "- Una cella senza frana censita non è una cella stabile.",
        "- Il raster 2024 è uscito l'11/06/2026, dopo gli eventi: niente qui dice quando frana.",
        "",
        "## Fonti",
        "",
        "Generated using European Union's Copernicus Land Monitoring Service information, with",
        "funding by the European Union; dati modificati (media per cella). Frane: ISPRA IFFI",
        "(CC BY-SA 4.0), FraneItalia e e-ITALICA.",
    ]
    return "\n".join(lines) + "\n"


async def run() -> int:
    raster = Path(
        os.environ.get(IMPERVIOUSNESS_RASTER_ENV) or radice_dati() / DEST_2024.relative_to("data")
    )
    samples = radice_dati() / "research" / "hrl"
    wanted = [a.strip() for a in os.environ.get(AOI_ENV, "").split(",") if a.strip()]
    async with lifespan_pool():
        aois = wanted or sorted(await list_aoi_ids())
        regions = [await load(a) for a in aois]
    total = sum(len(r.cells) for r in regions)
    log.info("soil_landslides.loaded", regions=len(regions), cells=total)
    try:
        values, transform, _ = compare.read(raster, "percent")
        soils = [zonal(values / 100.0, transform, r.boxes) for r in regions]
        boxes = {k: b for r in regions for k, b in r.boxes.items()}
        tiles = {z: _tile_soil(samples, t, boxes) for z, t in hrl_compare.TILES.items()}
    except (OSError, ValueError) as exc:
        log.error("soil_landslides.raster", error=str(exc)[:300])
        return 1
    cfg = lab.config()
    everywhere = [c for r in regions for c in r.cells]
    local = {z: with_soil(everywhere, soil) for z, soil in tiles.items()}
    with ProcessPoolExecutor(_WORKERS) as pool:
        # Le regioni grandi per prime: i processi finiscono insieme.
        order = sorted(range(len(regions)), key=lambda i: -len(regions[i].cells))
        by_tile = {z: pool.submit(comparison, cells, cfg) for z, cells in local.items()}
        jobs = {
            (i, t): pool.submit(measure, regions[i], soils[i], t) for i in order for t in TRUTHS
        }
        measured = [
            {
                "aoi": r.aoi,
                "cells": len(r.cells),
                **{t: jobs[i, t].result() for t in TRUTHS},
            }
            for i, r in enumerate(regions)
        ]
        doc: dict[str, Any] = {
            "regions": measured,
            "tiles": {
                z: {
                    "cells": len(local[z]),
                    "cases": sum(c.landslide for c in local[z]),
                    "comparison": job.result(),
                }
                for z, job in by_tile.items()
            },
        }
    doc["verdict"] = verdict(measured)
    doc["edges"] = EDGES
    doc["context"] = context(regions, soils)
    doc["dated_sources"] = {s: sum(r.sources[s] for r in regions) for s in DATED_SOURCES}
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    report = provenienza.scrivi_report(
        out / f"soil_landslides_{datetime.now(UTC):%Y-%m-%d}.md", markdown(doc)
    )
    report.with_suffix(".metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log.info("soil_landslides.done", report=str(report), **doc["verdict"])
    return 0


__all__ = [
    "context",
    "load",
    "markdown",
    "measure",
    "outcome",
    "run",
    "verdict",
    "with_soil",
    "zonal",
]
