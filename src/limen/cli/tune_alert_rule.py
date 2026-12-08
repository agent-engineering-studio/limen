"""``limen tune-alert-rule`` — ricerca vincolata della regola d'allerta (#872).

Sulle serie comune-giorno di un motore, scritte dai backtest, cerca come il
punteggio giornaliero diventa la grandezza confrontata con la soglia (vedi
``config/alert_rule_search.yaml``). Usa **solo la calibrazione**: i giorni del
periodo di calibrazione del catalogo, tagliati prima dell'inizio del periodo
sigillato del pericolo (#873), e gli eventi di quei giorni. La prova si legge
una volta sola, alla fine, per il gate della regola migliore contro quella di
oggi (#880): è il verdetto che la proposta porta con sé, non entra nella
ricerca. Più ricerche sulla stessa prova sono confronti multipli: per questo
l'attivazione chiede anche la prova prospettica sul sigillato.

Variabili:

* ``LIMEN_TUNE_HAZARD``  — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_TUNE_SERIES``  — i file delle serie (glob ammessi), obbligatoria;
* ``LIMEN_TUNE_ENGINE``  — l'etichetta del motore nelle serie (default ``V1``);
* ``LIMEN_TUNE_SAMPLER`` / ``_BUDGET`` / ``_SEED`` — sovrascrivono lo YAML;
* ``LIMEN_TUNE_COMPARE`` — ``1``: confronta grid, random e tpe allo stesso
  budget sui semi dello YAML;
* ``LIMEN_TRUTH_INDEPENDENT_ONLY`` / ``LIMEN_TRUTH_MIN_QUALITY`` — la verità
  senza le fonti tarate, o sopra una qualità (#874); spente di default.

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
from typing import Any, cast, get_args

from limen_ml import optimize as op

from limen.cli import provenienza
from limen.cli.benchmark import (
    REPORTS_DIR,
    _testo_config,
    eventi_veri,
    file_delle_serie,
    giorni_dei_periodi,
    soglia_pubblica,
    unisci_serie,
)
from limen.core import alert_rule_search as ars
from limen.core import benchmark as bm
from limen.core.catalogo_verita import configurazione, impronta
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters, build_catalogue_report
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


def _complete_trial(t: op.Trial) -> dict[str, Any]:
    """La prova con la regola intera: la proposta (``limen lab-params``) legge
    ``candidate`` e ha bisogno anche dell'aggregazione non cercata."""
    return {**t.to_dict(), "candidate": ars.canonical(t.candidate)}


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
    days: int,
    removed: int,
    events: int,
) -> str:
    best = study.best()
    counts = study.counts()
    lines = [
        f"# Regola d'allerta · {hazard.value} · {engine}",
        "",
        f"Ricerca `{study.sampler}`, seme {study.seed}, {len(study.trials)} prove: "
        f"{counts['feasible']} ammissibili, {counts['infeasible']} fuori vincolo, "
        f"{counts['not_evaluable']} non valutabili, {counts['failed']} fallite. "
        f"Solo calibrazione: {days} giorni ({removed} tolti perché nel periodo "
        f"sigillato), {events} eventi. Soglia scelta dal carico ≤ {p.carico_massimo:.0%}.",
        "",
        "| regola | recall con anticipo | carico | soglia |",
        "|---|---|---|---|",
        f"| oggi: {_rule(baseline.rule)} | {_pct(baseline.lead_recall)} | "
        f"{_pct(baseline.evaluation.carico if baseline.evaluation else None)} | "
        f"{'—' if baseline.cutoff is None else f'{baseline.cutoff:.4f}'} |",
    ]
    if best is None:
        lines += ["", "Nessuna regola ammissibile: niente da proporre.", ""]
    else:
        lines.append(
            f"| migliore: {_rule(ars.canonical(best.candidate))} | "
            f"{_pct(best.objectives['lead_recall'])} | "
            f"{_pct(best.objectives['load'])} | — |"
        )
        lines += ["", "## Fronte di Pareto (recall con anticipo contro carico)", ""]
        for t in study.pareto():
            lines.append(
                f"- prova {t.number}: {_rule(ars.canonical(t.candidate))}, recall "
                f"{_pct(t.objectives['lead_recall'])}, carico {_pct(t.objectives['load'])}"
            )
    if folds:
        lines += ["", "## Per fold di episodi (calibrazione)", ""]
        for nome, valori in folds.items():
            lines.append(f"- {nome}: " + ", ".join(_pct(v) for v in valori))
    if comparison:
        lines += [
            "",
            "## Campionatori allo stesso budget",
            "",
            "| campionatore | migliore (mediana dei semi) | semi senza nulla di ammissibile |",
            "|---|---|---|",
        ]
        for c in comparison:
            trovati = sorted(f for f in c.final if f is not None)
            mediana = trovati[len(trovati) // 2] if trovati else None
            lines.append(f"| {c.sampler} | {_pct(mediana)} | {len(c.final) - len(trovati)} |")
    lines += [
        "",
        "La ricerca usa solo la calibrazione e non cambia niente: se la regola migliore "
        "si applica lo decide il gate del benchmark sul periodo di prova (#873, #880).",
        "",
    ]
    return "\n".join(lines)


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_TUNE_HAZARD", "landslide").strip())
    engine = os.getenv("LIMEN_TUNE_ENGINE", "V1").strip()
    spec = os.getenv("LIMEN_TUNE_SERIES", "").strip()
    if not spec:
        log.error("tune.no_series", variable="LIMEN_TUNE_SERIES")
        return 2
    search = ars.search_config()
    sampler_name = os.getenv("LIMEN_TUNE_SAMPLER", search.sampler).strip()
    if sampler_name not in get_args(op.SamplerName):
        log.error("tune.bad_sampler", sampler=sampler_name, allowed=get_args(op.SamplerName))
        return 2
    sampler = cast("op.SamplerName", sampler_name)
    budget = int(os.getenv("LIMEN_TUNE_BUDGET", str(search.budget)))
    seed = int(os.getenv("LIMEN_TUNE_SEED", str(search.seed)))
    compare = os.getenv("LIMEN_TUNE_COMPARE", "").strip() == "1"

    p = bm.protocollo()
    cfg = configurazione()
    paths = file_delle_serie(spec)
    raw = {pp: pp.read_bytes() for pp in paths}
    series = unisci_serie([bm.leggi_serie_csv_gz(b) for b in raw.values()], hazard)
    if engine not in series:
        log.error("tune.no_engine", engine=engine, engines=sorted(series))
        return 2

    async with lifespan_pool():
        reading = await catalogo_verita_repo.leggi()
        sealed = {h.hazard_type: h.starts_on for h in await lab_holdout_repo.open_holdouts()}
    truth_filters = TruthFilters.from_env()
    corrected = build_catalogue_report(
        reading.segnalazioni, cfg, truth_filters, corrections=reading.corrections
    )
    catalogue = corrected.events
    catalogue_sig = impronta(catalogue, cfg)
    calibration_all, test_all = giorni_dei_periodi(series, hazard, cfg)
    days, cut = calibration_days(calibration_all, sealed.get(hazard.value))
    # La prova si ferma anche lei prima del periodo sigillato: il sigillato
    # lo legge solo l'ombra prospettica (#880), mai la ricerca.
    test_days, test_cut = calibration_days(test_all, sealed.get(hazard.value))
    kept = set(days)
    all_events = [e for e in eventi_veri(catalogue, hazard) if e.giorno in kept]
    cal_events = [
        e
        for e in eventi_veri([e for e in catalogue if e.periodo == "calibrazione"], hazard)
        if e.giorno in kept
    ]

    evaluator, baseline = ars.make_evaluator(series[engine], cal_events, days, p, all_events)
    space = search.search_space()
    study = op.run(op.Study(space, ars.OBJECTIVES, sampler, seed), evaluator, budget)
    best = study.best()
    best_rule = None if best is None else ars.canonical(best.candidate)
    ep_folds = ars.episode_folds(cal_events, search.episode_folds)
    folds: dict[str, list[float | None]] = {
        "oggi": ars.fold_recalls(
            series[engine], ars.BASELINE, cal_events, days, p, ep_folds, all_events
        )
    }
    if best_rule is not None:
        folds["migliore"] = ars.fold_recalls(
            series[engine], best_rule, cal_events, days, p, ep_folds, all_events
        )
    gate_test: dict[str, Any] | None = None
    if best_rule is not None:
        test_events = [
            e
            for e in eventi_veri([e for e in catalogue if e.periodo == "prova"], hazard)
            if e.giorno in set(test_days)
        ]
        gate_test = ars.gate_on_test(
            series[engine],
            best_rule,
            test_events,
            days,
            test_days,
            soglia_pubblica(hazard),
            p,
            [e for e in eventi_veri(catalogue, hazard) if e.giorno in set(days) | set(test_days)],
        )
        gate_test["sealed_days_removed"] = test_cut
    comparison = (
        op.compare_samplers(
            space, ars.OBJECTIVES, evaluator, budget=budget, seeds=search.compare_seeds
        )
        if compare
        else []
    )

    manifest: dict[str, Any] = {
        "hazard": hazard.value,
        "engine": engine,
        "series": {pp.name: hashlib.sha256(b).hexdigest() for pp, b in raw.items()},
        "truth_catalogue": catalogue_sig,
        "space_version": space.version,
        "search_yaml_sha256": hashlib.sha256(
            _testo_config("alert_rule_search.yaml").encode()
        ).hexdigest(),
        "protocol_sha256": hashlib.sha256(_testo_config("benchmark.yaml").encode()).hexdigest(),
        "sampler": sampler,
        "seed": seed,
        "budget": budget,
        "compare": compare,
        "calibration_days": [min(days).isoformat(), max(days).isoformat()] if days else None,
        "sealed_days_removed": cut,
        "provenienza": provenienza.provenienza(),
    }
    if truth_filters.active:
        manifest["truth_filters"] = truth_filters.as_dict()
    corrections = corrected.summary(reading.invalid_corrections)
    if corrections is not None:
        manifest["corrections"] = corrections
    signature = hashlib.sha256(
        json.dumps(
            {
                k: v
                for k, v in manifest.items()
                # `truth_catalogue` dice già la verità corretta; gli id no.
                if k not in ("provenienza", "calibration_days", "corrections")
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()[:12]
    name = f"tune_{hazard.value}_{signature}"
    metrics: dict[str, Any] = {
        "hazard": hazard.value,
        "engine": engine,
        "baseline": {
            "rule": dict(baseline.rule),
            "lead_recall": baseline.lead_recall,
            "load": baseline.evaluation.carico if baseline.evaluation else None,
            "cutoff": baseline.cutoff,
        },
        "best": None if best is None else _complete_trial(best),
        "gate_on_test": gate_test,
        "pareto": [_complete_trial(t) for t in study.pareto()],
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
        "manifest": f"{name}.manifest.json",
    }
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"{name}.md",
        report_body(
            hazard,
            engine,
            study,
            baseline,
            folds,
            comparison,
            p,
            days=len(days),
            removed=cut,
            events=len(cal_events),
        ),
    )
    log.info("tune.done", report=str(report), counts=study.counts())
    return 0
