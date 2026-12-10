"""``limen measure-graph`` — i segnali a monte distinguono gli eventi? Sola lettura (#831).

    limen measure-graph --hazard flood --aoi it-calabria --value flood_hazard_norm \\
        --estimate 2021-2023 --verify 2024-2026
    limen measure-graph --hazard landslide --aoi it-liguria --value score \\
        --estimate 2026-10-01:2026-10-31 --verify 2026-11-01:2026-11-30

Per ogni cella del dominio, dal grafo di drenaggio (``cell_flow_graph``, passo
``flow_graph`` del bootstrap o ``limen build-graph``):

* ``self`` — il valore della cella (la base di confronto);
* ``upstream_max`` / ``upstream_mean`` — massimo e media sulle celle
  strettamente a monte;
* ``self_or_upstream_max`` — il più grande dei due: cosa aggiunge il monte
  alla cella;
* ``upstream_cells`` — l'area contribuente, dal solo grafo.

Il valore è una colonna numerica di ``cell_static_factors`` oppure ``score``,
il massimo giornaliero del punteggio della cella (orizzonte 24 h) nel periodo,
letto un giorno alla volta. Per ogni periodo l'AUC stratificata per nodo
0,25° e fascia di quota (lo stesso metodo di ``limen measure``, #480), su
quante celle e con quante positive. Report Markdown e JSON in
``LIMEN_REPORTS_DIR``; non scrive nel database e non cambia nessun punteggio.

Anti-leakage: il grafo dipende solo dal DTM; una colonna statica non vede gli
eventi; ``score`` è letto sullo stesso periodo della verità, come ogni misura
di rilevazione — la base ``self`` ha lo stesso vantaggio, quindi il confronto
fra le colonne regge, il valore assoluto no.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from limen.cli import provenienza
from limen.cli.misura import COPERTURA_DEFAULT, FASCE_QUOTA, PASSO_NODO, anni
from limen.core.geo_graph import upstream_signal
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import lifespan_pool
from limen.data.repos import flow_graph_repo, misure_repo
from limen.data.repos.catalogo_verita_repo import landslide_overlay
from limen.ml.misure import Campione, auc_stratificata, strato

log = get_logger(__name__)

FEATURES = ("self", "upstream_max", "upstream_mean", "self_or_upstream_max", "upstream_cells")
SCORE = "score"


def build_subparser(top: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = top.add_parser(
        "measure-graph",
        help="AUC dei segnali a monte dal grafo di drenaggio, sola lettura (#831)",
    )
    p.add_argument("--hazard", required=True, choices=["flood", "landslide"])
    p.add_argument("--aoi", action="append", required=True, help="AOI (ripetibile)")
    p.add_argument(
        "--value", required=True, help=f"colonna numerica di cell_static_factors, o {SCORE!r}"
    )
    p.add_argument("--estimate", required=True, help="AAAA-AAAA o AAAA-MM-GG:AAAA-MM-GG")
    p.add_argument("--verify", required=True, help="AAAA-AAAA o AAAA-MM-GG:AAAA-MM-GG")
    p.add_argument("--coverage", type=float, default=None, help="quota allagata per dire positiva")


def period(testo: str) -> tuple[date, date]:
    """``AAAA-AAAA`` come ``limen measure``, o due date ``AAAA-MM-GG:AAAA-MM-GG``."""
    if ":" not in testo:
        return anni(testo)
    a, _, b = testo.partition(":")
    try:
        dal, al = date.fromisoformat(a), date.fromisoformat(b)
    except ValueError as exc:
        raise ValueError(f"periodo: {testo!r}, atteso AAAA-MM-GG:AAAA-MM-GG") from exc
    if al < dal:
        raise ValueError(f"periodo: {testo!r} va all'indietro")
    return dal, al


@dataclass(frozen=True, slots=True)
class FeatureResult:
    feature: str
    cells: int
    positives: int
    auc: float | None
    strata: int


def features_for(
    downstream: Mapping[str, str | None],
    values: Mapping[str, float],
    upstream_counts: Mapping[str, int],
) -> dict[str, dict[str, float]]:
    """Le cinque feature per cella; una cella senza la feature non c'è.

    ``upstream_max``/``upstream_mean`` mancano dove nessuna cella a monte ha
    un valore (crinale, sorgente): «niente a monte» non è «monte calmo».
    """
    monte = upstream_signal(downstream, values)
    out: dict[str, dict[str, float]] = {f: {} for f in FEATURES}
    for cella, segnale in monte.items():
        proprio = values.get(cella)
        if proprio is not None:
            out["self"][cella] = proprio
            out["self_or_upstream_max"][cella] = (
                proprio if segnale.max is None else max(proprio, segnale.max)
            )
        if segnale.max is not None:
            out["upstream_max"][cella] = segnale.max
        if segnale.mean is not None:
            out["upstream_mean"][cella] = segnale.mean
        if cella in upstream_counts:
            out["upstream_cells"][cella] = float(upstream_counts[cella])
    return out


def evaluate(
    truth: list[misure_repo.CellaVerita], features: Mapping[str, Mapping[str, float]]
) -> list[FeatureResult]:
    """AUC stratificata di ogni feature sulle celle del dominio che la hanno."""
    risultati: list[FeatureResult] = []
    for nome in FEATURES:
        valori = features.get(nome, {})
        righe = [t for t in truth if t.cell_id in valori]
        if not righe:
            risultati.append(FeatureResult(nome, 0, 0, None, 0))
            continue
        campione = Campione(
            valori=np.array([valori[t.cell_id] for t in righe], dtype=float),
            positive=np.array([t.positiva for t in righe], dtype=bool),
            strati=np.array(
                [strato(t.lon, t.lat, t.quota, passo=PASSO_NODO, fasce=FASCE_QUOTA) for t in righe]
            ),
        )
        a, strati = auc_stratificata(campione)
        risultati.append(FeatureResult(nome, len(righe), int(campione.positive.sum()), a, strati))
    return risultati


def _fmt(a: float | None) -> str:
    return "—" if a is None or math.isnan(a) else f"{a:.3f}"


def report(
    *,
    hazard: HazardType,
    value: str,
    aois: list[str],
    coverage: float | None,
    graph: Mapping[str, int],
    periods: list[tuple[str, list[FeatureResult]]],
) -> tuple[str, dict[str, Any]]:
    verita = (
        "cella che contiene almeno un evento di `landslide_events` del periodo"
        if hazard is HazardType.LANDSLIDE
        else f"cella allagata per almeno {coverage:.0%} (Copernicus EMS), dentro le maschere"
    )
    righe = [
        f"# Segnali a monte di `{value}` contro il pericolo {hazard.value} (#831)",
        "",
        f"AOI: {', '.join(aois)}. Grafo: {graph['cells']} celle, {graph['outlets']} sbocchi. "
        f"Positiva: {verita}. Strati: nodo {PASSO_NODO}° e fascia di quota "
        f"(confini {', '.join(f'{f:g}' for f in FASCE_QUOTA)} m). Sola misura: nessun "
        "punteggio cambia.",
        "",
    ]
    doc: dict[str, Any] = {
        "hazard": hazard.value,
        "value": value,
        "aois": aois,
        "coverage": coverage,
        "graph": dict(graph),
        "periods": {},
    }
    for nome, risultati in periods:
        righe += [
            f"## {nome}",
            "",
            "| feature | celle | positive | AUC stratificata | strati |",
            "|---|---:|---:|---:|---:|",
            *(
                f"| `{r.feature}` | {r.cells} | {r.positives} | {_fmt(r.auc)} | {r.strata} |"
                for r in risultati
            ),
            "",
        ]
        doc["periods"][nome] = [
            {
                "feature": r.feature,
                "cells": r.cells,
                "positives": r.positives,
                "auc": r.auc,
                "strata": r.strata,
            }
            for r in risultati
        ]
    righe += [
        "Lettura: `self_or_upstream_max` sopra `self` nel periodo di verifica è il valore "
        "incrementale del monte; sotto 0,5 i valori bassi hanno più eventi.",
    ]
    return "\n".join(righe), doc


async def run(args: argparse.Namespace) -> int:
    hazard = HazardType(args.hazard)
    coverage = (
        None
        if hazard is HazardType.LANDSLIDE
        else (args.coverage if args.coverage is not None else COPERTURA_DEFAULT[hazard])
    )
    try:
        date_periodi = [("estimate", period(args.estimate)), ("verify", period(args.verify))]
    except ValueError as exc:
        log.error("measure_graph.args", error=str(exc))
        return 2
    aois: list[str] = list(args.aoi)
    periods: list[tuple[str, list[FeatureResult]]] = []
    async with lifespan_pool():
        downstream = await flow_graph_repo.downstream_map(aois)
        if not downstream:
            log.error("measure_graph.no_graph", aoi=aois, hint="limen build-graph")
            return 1
        counts = await flow_graph_repo.upstream_cells(aois)
        overlay = await landslide_overlay() if hazard is HazardType.LANDSLIDE else None
        statici: dict[str, float] = {}
        if args.value != SCORE:
            try:
                for aoi in aois:
                    statici.update(await misure_repo.valori_statici(aoi, args.value))
            except ValueError as exc:
                log.error("measure_graph.args", error=str(exc))
                return 2
        for nome, (dal, al) in date_periodi:
            truth: list[misure_repo.CellaVerita] = []
            valori: dict[str, float] = statici
            if args.value == SCORE:
                valori = {}
            for aoi in aois:
                truth += await misure_repo.verita_aoi(
                    hazard, aoi, dal=dal, al=al, copertura=coverage or 0.0, overlay=overlay
                )
                if args.value == SCORE:
                    valori.update(await misure_repo.punteggi_massimi(hazard, aoi, dal=dal, al=al))
            if not truth:
                log.error("measure_graph.empty", period=nome, dal=str(dal), al=str(al))
                return 1
            risultati = evaluate(truth, features_for(downstream, valori, counts))
            periods.append((f"{nome} {dal}:{al}", risultati))
    graph = {
        "cells": len(downstream),
        "outlets": sum(1 for v in downstream.values() if v is None),
    }
    testo, doc = report(
        hazard=hazard, value=args.value, aois=aois, coverage=coverage, graph=graph, periods=periods
    )
    cartella = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
    cartella.mkdir(parents=True, exist_ok=True)
    uscita = cartella / f"measure_graph_{hazard.value}_{args.value}.md"
    provenienza.scrivi_report(uscita, testo)
    uscita.with_suffix(".json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log.info("measure_graph.done", report=str(uscita))
    return 0
