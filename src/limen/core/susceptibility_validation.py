"""La suscettibilità senza IFFI contro la S di produzione, sulle stesse celle (#815).

Il modello a rapporto di frequenza di :mod:`limen_core.susceptibility`
(pendenza, litologia, uso del suolo, TWI; **non** la densità IFFI) viene
stimato e misurato con la validazione incrociata a blocchi spaziali dello
stesso pacchetto: blocchi di ``block_m`` metri in EPSG:3035, distribuiti a
giro sulle pieghe, con un margine di blocchi tolto dall'addestramento. Una
divisione a caso misurerebbe la memoria della mappa, non il modello.

Sulle stesse pieghe girano, senza stimare niente, la S di produzione
(``s_static``) e la densità IFFI da sola: i numeri da battere. Oltre all'AUC
con l'intervallo bootstrap per blocchi: la curva ROC, la correlazione di
rango con S e l'accordo fra le classi (quintili della regione).

Misura soltanto: niente di qui entra nel punteggio. Funzioni pure, nessun
I/O; le righe arrivano da :mod:`limen.data.repos.susceptibility_repo`.
"""

from __future__ import annotations

import bisect
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from limen_core.susceptibility import (
    BlockInterval,
    SpatialCV,
    bins,
    block_bootstrap,
    fixed,
    frequency_ratio,
    frequency_ratio_fit,
    spatial_cv,
)

#: Le fasce di pendenza (gradi) e di TWI del protocollo: le stesse della prova
#: di limen-core sull'Appennino bolognese. Sono della misura, non del motore.
SLOPE_EDGES: tuple[float, ...] = (5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0, 45.0)
TWI_EDGES: tuple[float, ...] = (4.0, 6.0, 8.0, 10.0, 12.0)
#: Le classi dell'accordo: quintili delle celle della regione.
CLASSES = 5
#: I punti della curva ROC nel report.
ROC_POINTS = 21
#: Quanti valori della distribuzione si tengono per i percentili dell'anteprima.
QUANTILES = 101


@dataclass(frozen=True, slots=True)
class CellFactors:
    """Gli strati che il modello senza IFFI legge; ``None`` è «ignoto», non zero."""

    slope_deg: float | None
    lithology: str | None
    landuse_code: str | None
    twi: float | None


@dataclass(frozen=True, slots=True)
class CellRow:
    """Una cella della regione: posizione in EPSG:3035, strati, S, verità."""

    cell_id: str
    x: float
    y: float
    factors: CellFactors
    s_static: float | None
    iffi_density: float | None
    label: bool


def _text(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def factor_readers(
    slope_edges: Sequence[float] = SLOPE_EDGES,
    twi_edges: Sequence[float] = TWI_EDGES,
) -> dict[str, Callable[[CellFactors], str | None]]:
    """Il nome di ogni fattore e la classe che dà a una cella."""
    slope = bins(slope_edges)
    twi = bins(twi_edges)
    return {
        "slope": lambda f: slope(f.slope_deg),
        "lithology": lambda f: _text(f.lithology),
        "land_cover": lambda f: _text(f.landuse_code),
        "twi": lambda f: twi(f.twi),
    }


def _on_rows(
    readers: Mapping[str, Callable[[CellFactors], str | None]],
) -> dict[str, Callable[[CellRow], str | None]]:
    """Gli stessi lettori, applicati agli strati di una riga."""

    def on_row(of: Callable[[CellFactors], str | None]) -> Callable[[CellRow], str | None]:
        return lambda r: of(r.factors)

    return {name: on_row(of) for name, of in readers.items()}


# --------------------------------------------------------------------------- metriche


def _ranks(values: Sequence[float]) -> list[float]:
    """Il rango di ogni valore (da 1), la media dei ranghi ai pari merito."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        mean = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = mean
        i = j + 1
    return ranks


def spearman(a: Sequence[float], b: Sequence[float]) -> float | None:
    """La correlazione di rango di Spearman; ``None`` sotto tre coppie o senza varianza."""
    if len(a) != len(b):
        raise ValueError(f"{len(a)} valori contro {len(b)}")
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    if va == 0 or vb == 0:
        return None
    return cov / math.sqrt(va * vb)


def quantile_classes(values: Sequence[float], classes: int = CLASSES) -> list[int]:
    """La classe (0 … ``classes``-1) di ogni valore per quantili; i pari merito insieme."""
    if classes < 2:
        raise ValueError(f"classes deve essere almeno 2, non {classes}")
    n = len(values)
    return [min(classes - 1, int((r - 1) * classes / n)) for r in _ranks(values)]


@dataclass(frozen=True, slots=True)
class Agreement:
    """Quanto due punteggi mettono le celle nella stessa classe."""

    cells: int
    classes: int
    #: Quota di celle nella stessa classe.
    exact: float
    #: Quota a una classe al più di distanza.
    within_one: float
    #: Kappa di Cohen: l'accordo oltre quello del caso.
    kappa: float | None


def class_agreement(a: Sequence[float], b: Sequence[float], classes: int = CLASSES) -> Agreement:
    """L'accordo fra le classi per quantili di ``a`` e di ``b`` sulle stesse celle."""
    if len(a) != len(b):
        raise ValueError(f"{len(a)} valori contro {len(b)}")
    if not a:
        return Agreement(0, classes, 0.0, 0.0, None)
    ca, cb = quantile_classes(a, classes), quantile_classes(b, classes)
    n = len(ca)
    exact = sum(x == y for x, y in zip(ca, cb, strict=True)) / n
    near = sum(abs(x - y) <= 1 for x, y in zip(ca, cb, strict=True)) / n
    chance = sum((ca.count(k) / n) * (cb.count(k) / n) for k in range(classes))
    kappa = None if chance >= 1 else (exact - chance) / (1 - chance)
    return Agreement(n, classes, exact, near, kappa)


def roc_points(
    cases: Sequence[float], controls: Sequence[float], points: int = ROC_POINTS
) -> list[tuple[float, float]]:
    """``(falsi positivi, veri positivi)``: la curva intera, ridotta a ``points`` punti.

    Da ``(0, 0)`` a ``(1, 1)``, con il punto a ogni soglia distinta prima di
    sfoltire; vuota senza un caso o senza un controllo.
    """
    if not cases or not controls or points < 2:
        return []
    sc, sn = sorted(cases), sorted(controls)
    curve = [(0.0, 0.0)]
    for t in sorted({*cases, *controls}, reverse=True):
        tpr = (len(sc) - bisect.bisect_left(sc, t)) / len(sc)
        fpr = (len(sn) - bisect.bisect_left(sn, t)) / len(sn)
        curve.append((fpr, tpr))
    if len(curve) <= points:
        return curve
    return [curve[round(k * (len(curve) - 1) / (points - 1))] for k in range(points)]


# --------------------------------------------------------------------------- validazione


@dataclass(frozen=True, slots=True)
class ValidationProtocol:
    """Le manopole della misura: tutte nel report, perché la si possa rifare."""

    block_m: float = 5000.0
    folds: int = 5
    buffer_blocks: int = 1
    prior: float = 1.0
    resamples: int = 1000
    seed: int = 0
    slope_edges: tuple[float, ...] = SLOPE_EDGES
    twi_edges: tuple[float, ...] = TWI_EDGES


@dataclass(frozen=True, slots=True)
class Validation:
    """Il modello senza IFFI, S di produzione e densità IFFI sulle stesse pieghe."""

    protocol: ValidationProtocol
    cells: int
    cases: int
    #: Quota di celle con ogni fattore noto.
    coverage: Mapping[str, float]
    auc: Mapping[str, BlockInterval]
    #: ``AUC(senza IFFI) - AUC(altro)``, con l'intervallo sugli stessi blocchi.
    difference: Mapping[str, BlockInterval]
    fold_aucs: Mapping[str, list[float]]
    roc: Mapping[str, list[tuple[float, float]]]
    #: Spearman fra il punteggio fuori piega senza IFFI e ciascun riferimento.
    rank_correlation: Mapping[str, float | None]
    agreement: Agreement
    blocks: int = field(default=0)


MODEL = "no_iffi"
PRODUCTION = "s_static"
IFFI_ONLY = "iffi_density"


def validate(rows: Sequence[CellRow], protocol: ValidationProtocol | None = None) -> Validation:
    """Valida il modello senza IFFI contro S e la densità IFFI. ``ValueError`` se non si può.

    Una piega che in addestramento non ha frane (o solo frane) non ha
    rapporti da stimare: è un ``ValueError`` di :func:`frequency_ratio`, e la
    misura non ha senso su quella regione con quei blocchi.
    """
    p = protocol or ValidationProtocol()
    readers = factor_readers(p.slope_edges, p.twi_edges)

    def run(fit: Callable[[Sequence[CellRow]], Callable[[CellRow], float | None]]) -> SpatialCV:
        return spatial_cv(
            rows,
            position=lambda r: (r.x, r.y),
            label=lambda r: r.label,
            fit=fit,
            block_m=p.block_m,
            folds=p.folds,
            buffer_blocks=p.buffer_blocks,
            seed=p.seed,
        )

    factors = _on_rows(readers)
    runs = {
        MODEL: run(frequency_ratio_fit(label=lambda r: r.label, factors=factors, prior=p.prior)),
        PRODUCTION: run(fixed(lambda r: r.s_static)),
        IFFI_ONLY: run(fixed(lambda r: r.iffi_density)),
    }

    def boot(cv: SpatialCV, versus: SpatialCV | None = None) -> BlockInterval:
        return block_bootstrap(cv, versus=versus, resamples=p.resamples, seed=p.seed)

    model = runs[MODEL]
    by_index = {h.index: h.score for h in model.held_out}
    roc: dict[str, list[tuple[float, float]]] = {}
    for name, cv in runs.items():
        scored = [h for h in cv.held_out if h.score is not None]
        roc[name] = roc_points(
            [h.score for h in scored if h.label and h.score is not None],
            [h.score for h in scored if not h.label and h.score is not None],
        )
    correlation: dict[str, float | None] = {}
    agreement = Agreement(0, CLASSES, 0.0, 0.0, None)
    for name, value in ((PRODUCTION, "s_static"), (IFFI_ONLY, "iffi_density")):
        pairs = [
            (s, float(v))
            for i, r in enumerate(rows)
            if (s := by_index.get(i)) is not None and (v := getattr(r, value)) is not None
        ]
        correlation[name] = spearman([a for a, _ in pairs], [b for _, b in pairs])
        if name == PRODUCTION:
            agreement = class_agreement([a for a, _ in pairs], [b for _, b in pairs])
    return Validation(
        protocol=p,
        cells=len(rows),
        cases=sum(r.label for r in rows),
        coverage={
            name: sum(of(r.factors) is not None for r in rows) / len(rows) if rows else 0.0
            for name, of in readers.items()
        },
        auc={name: boot(cv) for name, cv in runs.items()},
        difference={name: boot(model, runs[name]) for name in (PRODUCTION, IFFI_ONLY)},
        fold_aucs={name: cv.fold_aucs for name, cv in runs.items()},
        roc=roc,
        rank_correlation=correlation,
        agreement=agreement,
        blocks=len({h.block for h in model.held_out}),
    )


# --------------------------------------------------------------------------- report

_NOMI = {
    MODEL: "Modello senza IFFI (pendenza, litologia, uso del suolo, TWI)",
    PRODUCTION: "S di produzione (`s_static`)",
    IFFI_ONLY: "Densità IFFI da sola (`iffi_density_500`)",
}


def _interval(i: BlockInterval) -> dict[str, Any]:
    return {
        "value": i.auc,
        "low": i.low,
        "high": i.high,
        "blocks": i.blocks,
        "cases": i.cases,
        "controls": i.controls,
    }


def metrics(v: Validation, *, aoi_id: str, truth: str) -> dict[str, Any]:
    """Le metriche in JSON, per il laboratorio e per ``archivia-report``."""
    p = v.protocol
    return {
        "aoi_id": aoi_id,
        "truth": truth,
        "cells": v.cells,
        "cases": v.cases,
        "blocks": v.blocks,
        "protocol": {
            "block_m": p.block_m,
            "folds": p.folds,
            "buffer_blocks": p.buffer_blocks,
            "prior": p.prior,
            "resamples": p.resamples,
            "seed": p.seed,
            "slope_edges": list(p.slope_edges),
            "twi_edges": list(p.twi_edges),
        },
        "coverage": dict(v.coverage),
        "auc": {name: _interval(i) for name, i in v.auc.items()},
        "difference": {name: _interval(i) for name, i in v.difference.items()},
        "fold_aucs": dict(v.fold_aucs),
        "roc": {name: [list(pt) for pt in pts] for name, pts in v.roc.items()},
        "rank_correlation": dict(v.rank_correlation),
        "class_agreement": {
            "cells": v.agreement.cells,
            "classes": v.agreement.classes,
            "exact": v.agreement.exact,
            "within_one": v.agreement.within_one,
            "kappa": v.agreement.kappa,
        },
    }


def _num(x: float | None, digits: int = 3) -> str:
    return "—" if x is None else f"{x:.{digits}f}"


def _ci(i: BlockInterval) -> str:
    return f"{_num(i.auc)} [{_num(i.low)}, {_num(i.high)}]"


_VERITA = {
    "iffi": (
        "celle toccate da un poligono o punto IFFI. **Attenzione**: la verità è "
        "IFFI e S contiene la densità IFFI, quindi S parte avvantaggiata in modo "
        "circolare; il confronto che decide è con una verità indipendente."
    ),
    "events": (
        "celle con almeno una frana datata di `landslide_events` (catalogo indipendente da IFFI)."
    ),
}


def markdown(v: Validation, *, aoi_id: str, truth: str) -> str:
    """Il report: AUC fuori piega, differenze, curva ROC, rango, classi."""
    p = v.protocol
    a = v.agreement
    righe = [
        f"# Suscettibilità senza IFFI contro S — {aoi_id}",
        "",
        "Misura sperimentale (#815): niente di questo report entra nel punteggio.",
        "",
        f"Verità: {_VERITA.get(truth, truth)}",
        "",
        f"Celle {v.cells}, con frana {v.cases}; {v.blocks} blocchi di {p.block_m:g} m "
        f"(EPSG:3035) in {p.folds} pieghe, margine {p.buffer_blocks} blocchi tolto "
        f"dall'addestramento; bootstrap per blocchi, {p.resamples} ricampionamenti, "
        f"seme {p.seed}; prior {p.prior:g}.",
        "",
        "## AUC fuori piega [95 %]",
        "",
        "| modello | AUC | AUC per piega |",
        "|---|---|---|",
    ]
    for name, i in v.auc.items():
        pieghe = ", ".join(f"{x:.3f}" for x in v.fold_aucs[name]) or "—"
        righe.append(f"| {_NOMI[name]} | {_ci(i)} | {pieghe} |")
    righe += [
        "",
        "## Differenze sugli stessi blocchi [95 %]",
        "",
        f"* senza IFFI - S di produzione: {_ci(v.difference[PRODUCTION])}",
        f"* senza IFFI - densità IFFI: {_ci(v.difference[IFFI_ONLY])}",
        "",
        "Un intervallo che non contiene lo zero è una differenza; uno che lo contiene no.",
        "",
        "## Accordo con S",
        "",
        f"* correlazione di rango (Spearman) con S: {_num(v.rank_correlation[PRODUCTION])}; "
        f"con la densità IFFI: {_num(v.rank_correlation[IFFI_ONLY])}",
        f"* classi ({a.classes} quantili, {a.cells} celle): stessa classe {a.exact:.1%}, "
        f"al più una di distanza {a.within_one:.1%}, kappa di Cohen {_num(a.kappa)}",
        "",
        "## Strati noti",
        "",
        "| fattore | celle con il dato |",
        "|---|---:|",
        *(f"| {name} | {share:.1%} |" for name, share in v.coverage.items()),
        "",
        "Un fattore ignoto non pesa (ln 1): la cella è valutata sugli strati che ha.",
        "",
        "## Curva ROC (falsi positivi, veri positivi)",
        "",
    ]
    for name, pts in v.roc.items():
        righe.append(f"* {_NOMI[name]}: " + " ".join(f"({x:.2f}, {y:.2f})" for x, y in pts))
    return "\n".join(righe) + "\n"


# --------------------------------------------------------------------------- anteprima


def _quantiles(values: Sequence[float], n: int = QUANTILES) -> list[float]:
    s = sorted(values)
    if not s:
        return []
    return [s[round(k * (len(s) - 1) / (n - 1))] for k in range(n)]


def preview_model(
    rows: Sequence[CellRow],
    v: Validation,
    *,
    aoi_id: str,
    truth: str,
    fitted_at: str,
) -> dict[str, Any]:
    """Il modello stimato su tutta la regione, in JSON, per l'anteprima della scheda.

    Porta i rapporti, le fasce, le distribuzioni del punteggio e di S nella
    regione (per i percentili) e le AUC della validazione che lo accompagna.
    """
    p = v.protocol
    readers = factor_readers(p.slope_edges, p.twi_edges)
    fr = frequency_ratio(
        rows,
        label=lambda r: r.label,
        factors=_on_rows(readers),
        prior=p.prior,
    )
    scores = [
        s
        for r in rows
        if (s := fr.score({name: of(r.factors) for name, of in readers.items()})) is not None
    ]
    return {
        "aoi_id": aoi_id,
        "truth": truth,
        "fitted_at": fitted_at,
        "cells": fr.cells,
        "cases": fr.cases,
        "prior": fr.prior,
        "slope_edges": list(p.slope_edges),
        "twi_edges": list(p.twi_edges),
        "ratios": {name: dict(table) for name, table in fr.ratios.items()},
        "score_quantiles": _quantiles(scores),
        "s_quantiles": _quantiles([r.s_static for r in rows if r.s_static is not None]),
        "auc": {name: i.auc for name, i in v.auc.items()},
    }
