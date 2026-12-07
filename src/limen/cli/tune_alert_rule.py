"""``limen tune-alert-rule`` — ricerca vincolata della regola d'allerta (#872).

Sulle serie comune-giorno di un motore, scritte dai backtest, cerca come il
punteggio giornaliero diventa la grandezza confrontata con la soglia (vedi
``config/alert_rule_search.yaml``). Usa **solo la calibrazione**: i giorni del
periodo di calibrazione del catalogo, tagliati prima dell'inizio del periodo
sigillato del pericolo (#873), e gli eventi di quei giorni. Il periodo di prova
non si legge.

Variabili:

* ``LIMEN_TUNE_HAZARD``  — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_TUNE_SERIES``  — i file delle serie (glob ammessi), obbligatoria;
* ``LIMEN_TUNE_ENGINE``  — l'etichetta del motore nelle serie (default ``V1``);
* ``LIMEN_TUNE_SAMPLER`` / ``_BUDGET`` / ``_SEED`` — sovrascrivono lo YAML;
* ``LIMEN_TUNE_COMPARE`` — ``1``: confronta grid, random e tpe allo stesso
  budget sui semi dello YAML.

Scrive in ``LIMEN_REPORTS_DIR`` il report, ``tune_<pericolo>_<impronta>.metriche.json``
(con lo stato completo dello studio, ripristinabile) e il manifest. Misura e
propone soltanto: non cambia nessuna soglia né lo YAML del pericolo. A
decidere se una regola si applica è il gate del benchmark sul periodo di
prova (#873, #880).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from limen_ml import optimize as op

from limen.cli import provenienza
from limen.cli.benchmark import (
    REPORTS_DIR,
    _testo_config,
    eventi_veri,
    file_delle_serie,
    giorni_dei_periodi,
    unisci_serie,
)
from limen.core import alert_rule_search as ars
from limen.core import benchmark as bm
from limen.core.catalogo_verita import configurazione, deduplica, episodi, impronta
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo, lab_holdout_repo

log = get_logger(__name__)


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _rule(r: Mapping[str, op.Value]) -> str:
    agg = r["aggregation"]
    if agg == "day":
        return "giorno"
    if agg == "ewma":
        return f"ewma (peso {float(r['decay']):.2f})"
    return f"{agg} su {r['window_days']} giorni"


def calibration_days(
    calibrazione: Sequence[date], sealed_from: date | None
) -> tuple[list[date], int]:
    """I giorni di calibrazione prima del periodo sigillato, e quanti ne restano fuori."""
    if sealed_from is None:
        return list(calibrazione), 0
    kept = [g for g in calibrazione if g < sealed_from]
    return kept, len(calibrazione) - len(kept)


def report_body(
    hazard: HazardType,
    engine: str,
    study: op.Study,
    baseline: ars.RuleReading,
    folds: Mapping[str, list[float | None]],
    comparison: Sequence[op.SamplerComparison],
    p: bm.Protocollo,
    *,
    giorni: int,
    tagliati: int,
    eventi: int,
) -> str:
    best = study.best()
    counts = study.counts()
    righe = [
        f"# Regola d'allerta · {hazard.value} · {engine}",
        "",
        f"Ricerca `{study.sampler}`, seme {study.seed}, {len(study.trials)} prove: "
        f"{counts['feasible']} ammissibili, {counts['infeasible']} fuori vincolo, "
        f"{counts['not_evaluable']} non valutabili, {counts['failed']} fallite. "
        f"Solo calibrazione: {giorni} giorni ({tagliati} tolti perché nel periodo "
        f"sigillato), {eventi} eventi. Soglia scelta dal carico ≤ {p.carico_massimo:.0%}.",
        "",
        "| regola | recall con anticipo | carico | soglia |",
        "|---|---|---|---|",
        f"| oggi: {_rule(baseline.rule)} | {_pct(baseline.recall_certa)} | "
        f"{_pct(baseline.valutazione.carico if baseline.valutazione else None)} | "
        f"{'—' if baseline.cutoff is None else f'{baseline.cutoff:.4f}'} |",
    ]
    if best is None:
        righe += ["", "Nessuna regola ammissibile: niente da proporre.", ""]
    else:
        righe.append(
            f"| migliore: {_rule(best.candidate)} | {_pct(best.objectives['recall_certa'])} | "
            f"{_pct(best.objectives['load'])} | — |"
        )
        righe += ["", "## Fronte di Pareto (recall con anticipo contro carico)", ""]
        for t in study.pareto():
            righe.append(
                f"- prova {t.number}: {_rule(t.candidate)}, recall "
                f"{_pct(t.objectives['recall_certa'])}, carico {_pct(t.objectives['load'])}"
            )
    if folds:
        righe += ["", "## Per fold di episodi (calibrazione)", ""]
        for nome, valori in folds.items():
            righe.append(f"- {nome}: " + ", ".join(_pct(v) for v in valori))
    if comparison:
        righe += [
            "",
            "## Campionatori allo stesso budget",
            "",
            "| campionatore | migliore (mediana dei semi) | semi senza nulla di ammissibile |",
            "|---|---|---|",
        ]
        for c in comparison:
            trovati = sorted(f for f in c.final if f is not None)
            mediana = trovati[len(trovati) // 2] if trovati else None
            righe.append(f"| {c.sampler} | {_pct(mediana)} | {len(c.final) - len(trovati)} |")
    righe += [
        "",
        "La ricerca usa solo la calibrazione e non cambia niente: se la regola migliore "
        "si applica lo decide il gate del benchmark sul periodo di prova (#873, #880).",
        "",
    ]
    return "\n".join(righe)


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_TUNE_HAZARD", "landslide").strip())
    engine = os.getenv("LIMEN_TUNE_ENGINE", "V1").strip()
    spec = os.getenv("LIMEN_TUNE_SERIES", "").strip()
    if not spec:
        log.error("tune.no_series", variable="LIMEN_TUNE_SERIES")
        return 2
    cfg_search = ars.search_config()
    sampler: op.SamplerName = os.getenv("LIMEN_TUNE_SAMPLER", cfg_search.sampler).strip()  # type: ignore[assignment]  # validated by Study
    budget = int(os.getenv("LIMEN_TUNE_BUDGET", str(cfg_search.budget)))
    seed = int(os.getenv("LIMEN_TUNE_SEED", str(cfg_search.seed)))
    compare = os.getenv("LIMEN_TUNE_COMPARE", "").strip() == "1"

    p = bm.protocollo()
    cfg = configurazione()
    percorsi = file_delle_serie(spec)
    grezzi = {pp: pp.read_bytes() for pp in percorsi}
    serie = unisci_serie([bm.leggi_serie_csv_gz(b) for b in grezzi.values()], hazard)
    if engine not in serie:
        log.error("tune.no_engine", engine=engine, engines=sorted(serie))
        return 2

    async with lifespan_pool():
        lettura = await catalogo_verita_repo.leggi()
        sealed = {h.hazard_type: h.starts_on for h in await lab_holdout_repo.open_holdouts()}
    catalogo = episodi(deduplica(lettura.segnalazioni, cfg), cfg)
    firma_catalogo = impronta(catalogo, cfg)
    calibrazione, _prova = giorni_dei_periodi(serie, hazard, cfg)
    giorni, tagliati = calibration_days(calibrazione, sealed.get(hazard.value))
    scelti = set(giorni)
    tutti = [e for e in eventi_veri(catalogo, hazard) if e.giorno in scelti]
    in_cal = eventi_veri([e for e in catalogo if e.periodo == "calibrazione"], hazard)
    in_cal = [e for e in in_cal if e.giorno in scelti]

    evaluator, baseline = ars.make_evaluator(serie[engine], in_cal, giorni, p, tutti)
    space = cfg_search.search_space()
    study = op.run(op.Study(space, ars.OBJECTIVES, sampler, seed), evaluator, budget)
    best = study.best()
    folds_ep = ars.episode_folds(in_cal, cfg_search.episode_folds)
    folds: dict[str, list[float | None]] = {
        "oggi": ars.fold_recalls(serie[engine], ars.BASELINE, in_cal, giorni, p, folds_ep, tutti)
    }
    if best is not None:
        folds["migliore"] = ars.fold_recalls(
            serie[engine], best.candidate, in_cal, giorni, p, folds_ep, tutti
        )
    comparison = (
        op.compare_samplers(
            space,
            ars.OBJECTIVES,
            evaluator,
            budget=budget,
            seeds=cfg_search.compare_seeds,
        )
        if compare
        else []
    )

    impronta_serie = {pp.name: hashlib.sha256(b).hexdigest() for pp, b in grezzi.items()}
    manifest: dict[str, Any] = {
        "pericolo": hazard.value,
        "motore": engine,
        "serie": impronta_serie,
        "catalogo_verita": firma_catalogo,
        "spazio": space.version,
        "ricerca_yaml_sha256": hashlib.sha256(
            _testo_config("alert_rule_search.yaml").encode()
        ).hexdigest(),
        "protocollo_sha256": hashlib.sha256(_testo_config("benchmark.yaml").encode()).hexdigest(),
        "giorni_calibrazione": [min(giorni).isoformat(), max(giorni).isoformat()]
        if giorni
        else None,
        "giorni_sigillati_tolti": tagliati,
        "provenienza": provenienza.provenienza(),
    }
    firma = hashlib.sha256(
        json.dumps(
            {k: manifest[k] for k in ("pericolo", "motore", "serie", "spazio")}
            | {"sampler": sampler, "seed": seed, "budget": budget},
            sort_keys=True,
        ).encode()
    ).hexdigest()[:12]
    metriche: dict[str, Any] = {
        "pericolo": hazard.value,
        "motore": engine,
        "baseline": {
            "rule": dict(baseline.rule),
            "recall_certa": baseline.recall_certa,
            "load": baseline.valutazione.carico if baseline.valutazione else None,
            "cutoff": baseline.cutoff,
        },
        "best": None if best is None else best.to_dict(),
        "pareto": [t.to_dict() for t in study.pareto()],
        "counts": study.counts(),
        "folds": folds,
        "comparison": [
            {
                "sampler": c.sampler,
                "final": list(c.final),
                "counts": dict(c.counts),
                "seconds": c.seconds,
            }
            for c in comparison
        ],
        "study": study.state(),
        "manifest": f"tune_{hazard.value}_{firma}.manifest.json",
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    nome = f"tune_{hazard.value}_{firma}"
    (REPORTS_DIR / f"{nome}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (REPORTS_DIR / f"{nome}.metriche.json").write_text(
        json.dumps(metriche, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"{nome}.md",
        report_body(
            hazard,
            engine,
            study,
            baseline,
            folds,
            comparison,
            p,
            giorni=len(giorni),
            tagliati=tagliati,
            eventi=len(in_cal),
        ),
    )
    log.info("tune.done", report=str(report), counts=study.counts())
    return 0
