"""Il laboratorio di suscettibilità: S di produzione contro frequency ratio (#824).

Puro: niente DB, niente rete. Le celle le prepara
``data.repos.susceptibility_lab_repo``, il report lo scrive
``cli.susceptibility_lab``.

Il confronto:

* **FR** (frequency ratio, ``limen_core.susceptibility``) stimato sui soli
  blocchi di addestramento di una validazione incrociata per blocchi, con un
  margine di blocchi tolti attorno a quelli di prova; ogni cella riceve il
  punteggio del fold che l'ha tenuta fuori (*out-of-fold*). La stessa tabella
  rifatta su tutte le celle dà la curva di *successo*, che è memoria e non
  prova, ed è etichettata così.
* **S** di produzione, calcolata dal motore V1 dagli stessi fattori di
  ``limen calibrate`` (PAI e ``litho_weight`` compresi), e i suoi riferimenti:
  S senza il termine IFFI, la sola densità IFFI, la sola pendenza. Non si
  stimano su niente: girano sugli stessi fold, per confrontarli cella per
  cella con FR.
* Le metriche: AUC con l'intervallo bootstrap dei blocchi, le differenze da S
  sugli stessi ricampionamenti, PR-AUC, curve di successo/previsione con
  recall e precisione a quote di area fissate, accordo di classe per
  percentile. Tutto anche per **strato di affidabilità IFFI** del comune
  della cella (inventario denso, scarso, ignoto).

S e FR non sono sulla stessa scala, e nessuno dei due è una probabilità: il
confronto passa per i ranghi (AUC, curve, classi di percentile), mai per la
differenza dei valori.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from importlib import resources
from itertools import pairwise
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import yaml
from limen_core.susceptibility import (
    BlockInterval,
    FrequencyRatio,
    SpatialCV,
    bins,
    block_bootstrap,
    fixed,
    frequency_ratio,
    spatial_cv,
)
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from limen.core.models.risk import CellFeatureBundle, DynamicInputs, StaticFactors
from limen.core.scoring.engine import MultiFactorScoringEngine

CONFIG_FILE = "susceptibility_lab.yaml"

#: Le colonne di ``cell_static_factors`` (più ``susc_ispra``) che il
#: laboratorio legge: numeriche, poi testuali.
NUMERIC_COLUMNS: tuple[str, ...] = (
    "slope_deg",
    "elevation_m",
    "twi",
    "curvature",
    "aspect_deg",
    "litho_weight",
    "iffi_density_500",
    "pai_class_norm",
    "susc_ispra",
)
TEXT_COLUMNS: tuple[str, ...] = ("lithology", "landuse_code")

Stratum = Literal["dense", "thin", "unknown"]
STRATA: tuple[Stratum, ...] = ("dense", "thin", "unknown")
_STRATUM_IT: dict[str, str] = {
    "all": "tutte",
    "dense": "IFFI denso",
    "thin": "IFFI scarso",
    "unknown": "affidabilità ignota",
}

#: I riferimenti fissi (non stimati): nome → descrizione.
S_MODEL = "s"
FR_MODEL = "fr"
FIXED_MODELS: dict[str, str] = {
    S_MODEL: "S di produzione (motore V1)",
    "s_without_iffi": "S senza il termine IFFI",
    "iffi_density": "sola densità IFFI",
    "slope": "sola pendenza",
}


# --------------------------------------------------------------------------- config


class CvConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    block_m: float = Field(gt=0.0)
    folds: int = Field(ge=2)
    buffer_blocks: int = Field(ge=0)
    seed: int


class BootstrapConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    resamples: int = Field(ge=1)
    level: float = Field(gt=0.0, lt=1.0)
    seed: int


class FactorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    column: str
    edges: tuple[float, ...] | None = None
    prefix: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _shape(self) -> FactorConfig:
        if self.column in NUMERIC_COLUMNS:
            if self.edges is None or self.prefix is not None:
                raise ValueError(f"{self.column} is numeric: it wants `edges`, not `prefix`")
            if not self.edges or any(b <= a for a, b in pairwise(self.edges)):
                raise ValueError(f"{self.column}: edges must be strictly increasing")
        elif self.column in TEXT_COLUMNS:
            if self.edges is not None:
                raise ValueError(f"{self.column} is a category: no `edges`")
        else:
            raise ValueError(
                f"{self.column!r} is not a column the lab reads "
                f"({', '.join(NUMERIC_COLUMNS + TEXT_COLUMNS)})"
            )
        return self


class VariantConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    drop: tuple[str, ...] = Field(min_length=1)


class FrConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    prior: float = Field(ge=0.0)
    factors: dict[str, FactorConfig] = Field(min_length=1)
    variants: dict[str, VariantConfig] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _variants(self) -> FrConfig:
        for name, v in self.variants.items():
            if name in FIXED_MODELS or name == FR_MODEL:
                raise ValueError(f"variant {name!r} shadows a model of the lab")
            unknown = sorted(set(v.drop) - set(self.factors))
            if unknown:
                raise ValueError(f"variant {name}: unknown factors {unknown}")
            if set(v.drop) >= set(self.factors):
                raise ValueError(f"variant {name} drops every factor")
        return self


class RateCurveConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    area_shares: tuple[float, ...] = Field(min_length=1)

    @field_validator("area_shares")
    @classmethod
    def _shares(cls, v: tuple[float, ...]) -> tuple[float, ...]:
        if any(not 0.0 < s <= 1.0 for s in v) or any(b <= a for a, b in pairwise(v)):
            raise ValueError("area_shares must be increasing, in (0, 1]")
        return v


class AgreementConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    classes: int = Field(ge=2)


class LabConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    cv: CvConfig
    bootstrap: BootstrapConfig
    fr: FrConfig
    rate_curve: RateCurveConfig
    agreement: AgreementConfig


def parse_config(text: str) -> LabConfig:
    return LabConfig.model_validate(yaml.safe_load(text))


def config_text() -> str:
    return resources.files("limen.config").joinpath(CONFIG_FILE).read_text("utf-8")


@cache
def config() -> LabConfig:
    return parse_config(config_text())


# --------------------------------------------------------------------------- cells


@dataclass(frozen=True, slots=True)
class LabCell:
    """Una cella: posizione in EPSG:3035, verità IFFI, strato, valori dei fattori."""

    cell_id: str
    x: float
    y: float
    landslide: bool
    stratum: Stratum
    values: Mapping[str, float | str | None]


def stratum_of(thin: bool | None) -> Stratum:
    """Lo strato dal giudizio sull'inventario del comune (``inventario_scarso``)."""
    if thin is None:
        return "unknown"
    return "thin" if thin else "dense"


def _position(c: LabCell) -> tuple[float, float]:
    return (c.x, c.y)


def _label(c: LabCell) -> bool:
    return c.landslide


def _num(v: float | str | None) -> float | None:
    if v is None:
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def classifier(f: FactorConfig) -> Callable[[LabCell], str | None]:
    """La classe di una cella per un fattore; ``None`` quando il valore manca."""
    if f.edges is not None:
        of = bins(f.edges)

        def numeric(c: LabCell) -> str | None:
            return of(_num(c.values.get(f.column)))

        return numeric

    def category(c: LabCell) -> str | None:
        v = c.values.get(f.column)
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            return None
        return s[: f.prefix] if f.prefix is not None else s

    return category


def fr_factors(
    cfg: FrConfig, drop: Sequence[str] = ()
) -> dict[str, Callable[[LabCell], str | None]]:
    return {n: classifier(f) for n, f in cfg.factors.items() if n not in drop}


def fr_fit(
    factors: Mapping[str, Callable[[LabCell], str | None]], prior: float
) -> Callable[[Sequence[LabCell]], Callable[[LabCell], float | None]]:
    """FR come ``fit`` di ``spatial_cv``: vede solo le celle che riceve.

    Un fold senza frane (o senza altro) fra le celle di addestramento non
    stima niente: le sue celle di prova restano senza punteggio e contano in
    ``unscored``, non a 0.
    """

    def fit(train: Sequence[LabCell]) -> Callable[[LabCell], float | None]:
        try:
            model = frequency_ratio(train, label=_label, factors=factors, prior=prior)
        except ValueError:
            return lambda _c: None

        def score(c: LabCell) -> float | None:
            return model.score({n: of(c) for n, of in factors.items()})

        return score

    return fit


# --------------------------------------------------------------------------- production S


def production_s(
    engine: MultiFactorScoringEngine,
    *,
    aoi_id: str,
    cell: LabCell,
    with_iffi: bool = True,
    valuation_time: datetime | None = None,
) -> float:
    """La S del motore V1 dai fattori di ``limen calibrate``.

    ``with_iffi=False`` toglie la densità IFFI: il suo termine vale 0 come per
    una cella senza il dato, senza ripesare gli altri (l'ordine delle celle,
    che è ciò che si misura, non cambia per un fattore di scala).
    """
    v = cell.values
    static = StaticFactors(
        cell_id=cell.cell_id,
        iffi_density_500=_num(v.get("iffi_density_500")) if with_iffi else None,
        slope_deg=_num(v.get("slope_deg")),
        pai_class_norm=_num(v.get("pai_class_norm")),
        litho_weight=_num(v.get("litho_weight")),
        susc_ispra=_num(v.get("susc_ispra")),
    )
    bundle = CellFeatureBundle(
        aoi_id=aoi_id,
        cell_id=cell.cell_id,
        static=static,
        dynamic=DynamicInputs(valuation_time=valuation_time or datetime.now(UTC)),
    )
    return float(engine.score(bundle).breakdown.s)


def fixed_scores(
    cells: Sequence[LabCell], engine: MultiFactorScoringEngine, *, aoi_id: str
) -> dict[str, dict[str, float | None]]:
    """I riferimenti fissi, per modello e per cella."""
    at = datetime.now(UTC)
    out: dict[str, dict[str, float | None]] = {n: {} for n in FIXED_MODELS}
    for c in cells:
        out[S_MODEL][c.cell_id] = production_s(engine, aoi_id=aoi_id, cell=c, valuation_time=at)
        out["s_without_iffi"][c.cell_id] = production_s(
            engine, aoi_id=aoi_id, cell=c, with_iffi=False, valuation_time=at
        )
        out["iffi_density"][c.cell_id] = _num(c.values.get("iffi_density_500"))
        out["slope"][c.cell_id] = _num(c.values.get("slope_deg"))
    return out


# --------------------------------------------------------------------------- metrics


def _finite(
    scores: Sequence[float | None], labels: Sequence[bool]
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.bool_]]:
    keep = [i for i, s in enumerate(scores) if s is not None and math.isfinite(s)]
    return (
        np.array([scores[i] for i in keep], dtype=float),
        np.array([labels[i] for i in keep], dtype=bool),
    )


def rate_curve(scores: Sequence[float | None], labels: Sequence[bool]) -> list[tuple[float, float]]:
    """La curva di successo/previsione: (quota di celle segnalate, quota di frane catturate).

    Le celle si segnalano dal punteggio più alto; i pari entrano insieme (un
    punto per gruppo di pari, e fra due punti la retta, che è l'attesa di un
    ordine a caso fra i pari). Le celle senza punteggio ne restano fuori.
    Vuota senza una frana.
    """
    s, y = _finite(scores, labels)
    n, cases = len(s), int(y.sum())
    if n == 0 or cases == 0:
        return []
    order = np.argsort(-s, kind="stable")
    s, y = s[order], y[order]
    ends = np.flatnonzero(np.r_[s[1:] != s[:-1], True])
    caught = np.cumsum(y)[ends]
    return [(0.0, 0.0)] + [
        (float(e + 1) / n, float(k) / cases) for e, k in zip(ends, caught, strict=True)
    ]


def capture_at(curve: Sequence[tuple[float, float]], share: float) -> float | None:
    """La quota di frane catturate segnalando ``share`` delle celle."""
    if not curve:
        return None
    xs = [p[0] for p in curve]
    ys = [p[1] for p in curve]
    return float(np.interp(share, xs, ys))


def area_under(curve: Sequence[tuple[float, float]]) -> float | None:
    if not curve:
        return None
    xs = np.array([p[0] for p in curve])
    ys = np.array([p[1] for p in curve])
    return float(np.sum((xs[1:] - xs[:-1]) * (ys[1:] + ys[:-1]) / 2.0))


def pr_auc(scores: Sequence[float | None], labels: Sequence[bool]) -> float | None:
    """La precisione media (area sotto precisione-recall), i pari come un solo passo."""
    s, y = _finite(scores, labels)
    cases = int(y.sum())
    if cases == 0 or cases == len(s):
        return None
    order = np.argsort(-s, kind="stable")
    s, y = s[order], y[order]
    ends = np.flatnonzero(np.r_[s[1:] != s[:-1], True])
    tp = np.cumsum(y)[ends].astype(float)
    flagged = (ends + 1).astype(float)
    recall = tp / cases
    precision = tp / flagged
    gains = np.diff(np.r_[0.0, recall])
    return float(np.sum(gains * precision))


def _average_ranks(v: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
    order = np.argsort(v, kind="stable")
    ranks = np.empty(len(v), dtype=float)
    sv = v[order]
    starts = np.flatnonzero(np.r_[True, sv[1:] != sv[:-1]])
    ends = np.r_[starts[1:], len(v)]
    for a, b in zip(starts, ends, strict=True):
        ranks[order[a:b]] = (a + b - 1) / 2.0
    return ranks


def percentile_classes(v: npt.NDArray[np.float64], classes: int) -> npt.NDArray[np.int64]:
    """La classe di percentile (0 … classes-1) di ogni valore; i pari nella stessa."""
    pct = (_average_ranks(v) + 0.5) / len(v)
    return np.minimum((pct * classes).astype(np.int64), classes - 1)


def agreement(a: Sequence[float | None], b: Sequence[float | None], classes: int) -> dict[str, Any]:
    """L'accordo per classe di percentile fra due punteggi, sulle celle che li hanno entrambi."""
    keep = [
        i
        for i, (x, z) in enumerate(zip(a, b, strict=True))
        if x is not None and z is not None and math.isfinite(x) and math.isfinite(z)
    ]
    n = len(keep)
    if n < 2:
        return {"cells": n, "classes": classes}
    va = np.array([a[i] for i in keep], dtype=float)
    vb = np.array([b[i] for i in keep], dtype=float)
    ca, cb = percentile_classes(va, classes), percentile_classes(vb, classes)
    matrix = np.zeros((classes, classes), dtype=np.int64)
    np.add.at(matrix, (ca, cb), 1)
    gap = np.abs(ca - cb)
    # Kappa pesata quadratica: 1 = stesse classi, 0 = l'accordo del caso.
    w = (np.subtract.outer(np.arange(classes), np.arange(classes)) ** 2) / (classes - 1) ** 2
    expected = np.outer(matrix.sum(axis=1), matrix.sum(axis=0)) / n
    denom = float((w * expected).sum())
    kappa = None if denom == 0 else 1.0 - float((w * matrix).sum()) / denom
    ra, rb = _average_ranks(va), _average_ranks(vb)
    spearman = None if ra.std() == 0 or rb.std() == 0 else float(np.corrcoef(ra, rb)[0, 1])
    return {
        "cells": n,
        "classes": classes,
        "same_class": float((gap == 0).mean()),
        "within_one_class": float((gap <= 1).mean()),
        "weighted_kappa": kappa,
        "spearman": spearman,
        "matrix": matrix.tolist(),
    }


def _interval(b: BlockInterval) -> dict[str, Any]:
    return {
        "value": b.auc,
        "low": b.low,
        "high": b.high,
        "blocks": b.blocks,
        "cases": b.cases,
        "controls": b.controls,
    }


# --------------------------------------------------------------------------- the lab


@dataclass(frozen=True, slots=True)
class ModelRun:
    name: str
    description: str
    #: ``fitted``: stimato nei fold (out-of-fold); ``fixed``: non stimato.
    kind: Literal["fixed", "fitted"]
    cv: SpatialCV
    #: Il modello rifatto su tutte le celle (curva di successo): solo per FR.
    refit: tuple[float | None, ...] | None = None


@dataclass(frozen=True, slots=True)
class LabRun:
    cells: tuple[LabCell, ...]
    models: tuple[ModelRun, ...]
    fr_table: FrequencyRatio | None

    def model(self, name: str) -> ModelRun:
        return next(m for m in self.models if m.name == name)


def _cv(
    rows: Sequence[LabCell],
    fit: Callable[[Sequence[LabCell]], Callable[[LabCell], float | None]],
    cfg: CvConfig,
) -> SpatialCV:
    return spatial_cv(
        rows,
        position=_position,
        label=_label,
        fit=fit,
        block_m=cfg.block_m,
        folds=cfg.folds,
        buffer_blocks=cfg.buffer_blocks,
        seed=cfg.seed,
    )


def run_lab(
    cells: Sequence[LabCell],
    cfg: LabConfig,
    fixed_table: Mapping[str, Mapping[str, float | None]],
) -> LabRun:
    """Tutti i modelli sugli stessi fold; FR stimato solo sui blocchi di addestramento."""
    rows = tuple(cells)
    models = [
        ModelRun(name, description, "fixed", _cv(rows, _fixed_fit(fixed_table[name]), cfg.cv))
        for name, description in FIXED_MODELS.items()
    ]
    fr_table: FrequencyRatio | None = None
    variants: dict[str, tuple[str, ...]] = {FR_MODEL: ()}
    variants.update({n: v.drop for n, v in cfg.fr.variants.items()})
    for name, drop in variants.items():
        factors = fr_factors(cfg.fr, drop)
        cv = _cv(rows, fr_fit(factors, cfg.fr.prior), cfg.cv)
        try:
            table = frequency_ratio(rows, label=_label, factors=factors, prior=cfg.fr.prior)
        except ValueError:
            table = None
        refit = tuple(
            None if table is None else table.score({n: of(c) for n, of in factors.items()})
            for c in rows
        )
        if name == FR_MODEL:
            fr_table = table
        description = "FR out-of-fold" + (f" senza {', '.join(drop)}" if drop else "")
        models.append(ModelRun(name, description, "fitted", cv, refit))
    return LabRun(rows, tuple(models), fr_table)


def _fixed_fit(
    table: Mapping[str, float | None],
) -> Callable[[Sequence[LabCell]], Callable[[LabCell], float | None]]:
    return fixed(lambda c: table.get(c.cell_id))


def _held_scores(m: ModelRun) -> list[float | None]:
    return [h.score for h in m.cv.held_out]


def fingerprint(cells: Sequence[LabCell]) -> str:
    """Lo sha256 delle celle (id, verità, strato, valori): cambia se cambia un dato."""
    h = hashlib.sha256()
    for c in sorted(cells, key=lambda c: c.cell_id):
        h.update(
            json.dumps(
                [c.cell_id, c.landslide, c.stratum, sorted(c.values.items(), key=lambda kv: kv[0])],
                sort_keys=True,
                default=str,
            ).encode()
        )
    return h.hexdigest()


def run_id(*, aoi_id: str, config_sha256: str, cells_sha256: str) -> str:
    return hashlib.sha256(f"{aoi_id}|{config_sha256}|{cells_sha256}".encode()).hexdigest()[:12]


def metrics(run: LabRun, cfg: LabConfig) -> dict[str, Any]:
    """Le metriche del laboratorio, serializzabili in JSON."""
    cells = run.cells
    labels = [c.landslide for c in cells]
    strata = [c.stratum for c in cells]
    groups: dict[str, Callable[[int], bool] | None] = {"all": None}
    for s in STRATA:
        if s in strata:
            groups[s] = (lambda name: lambda i: strata[i] == name)(s)

    data: dict[str, Any] = {
        "cells": len(cells),
        "landslide_cells": sum(labels),
        "strata": {
            s: {
                "cells": sum(1 for x in strata if x == s),
                "landslide_cells": sum(
                    1 for x, y in zip(strata, labels, strict=True) if x == s and y
                ),
            }
            for s in STRATA
        },
        "coverage": {
            name: (sum(1 for c in cells if of(c) is not None) / len(cells) if cells else None)
            for name, of in fr_factors(cfg.fr).items()
        },
    }

    b = cfg.bootstrap
    s_run = run.model(S_MODEL)
    models: dict[str, Any] = {}
    for m in run.models:
        per: dict[str, Any] = {}
        for g, where in groups.items():
            entry: dict[str, Any] = {
                "auc": _interval(
                    block_bootstrap(
                        m.cv, where=where, resamples=b.resamples, level=b.level, seed=b.seed
                    )
                )
            }
            if m.name != S_MODEL:
                entry["minus_s"] = _interval(
                    block_bootstrap(
                        m.cv,
                        versus=s_run.cv,
                        where=where,
                        resamples=b.resamples,
                        level=b.level,
                        seed=b.seed,
                    )
                )
            idx = [i for i in range(len(cells)) if where is None or where(i)]
            held = _held_scores(m)
            entry["pr_auc"] = pr_auc([held[i] for i in idx], [labels[i] for i in idx])
            entry["unscored"] = sum(1 for i in idx if held[i] is None)
            per[g] = entry
        prediction = rate_curve(_held_scores(m), labels)
        curves: dict[str, Any] = {"prediction": _curve_summary(prediction, cfg)}
        if m.refit is not None:
            curves["success"] = _curve_summary(rate_curve(list(m.refit), labels), cfg)
        models[m.name] = {
            "description": m.description,
            "kind": m.kind,
            "groups": per,
            "rate_curve": curves,
            "folds": [
                {
                    "fold": f.index,
                    "auc": f.auc,
                    "blocks": f.blocks,
                    "train": f.train,
                    "cases": f.cases,
                    "controls": f.controls,
                    "unscored": f.unscored,
                }
                for f in m.cv.folds
            ],
        }
    data["models"] = models

    fr_held = _held_scores(run.model(FR_MODEL))
    s_held = _held_scores(s_run)
    data["agreement"] = {
        g: agreement(
            [s_held[i] for i in range(len(cells)) if where is None or where(i)],
            [fr_held[i] for i in range(len(cells)) if where is None or where(i)],
            cfg.agreement.classes,
        )
        for g, where in groups.items()
    }
    data["fr_table"] = (
        None
        if run.fr_table is None
        else {
            "cases": run.fr_table.cases,
            "cells": run.fr_table.cells,
            "prior": run.fr_table.prior,
            "ln_ratios": {
                f: {c: math.log(r) for c, r in t.items()} for f, t in run.fr_table.ratios.items()
            },
        }
    )
    return data


def _curve_summary(curve: Sequence[tuple[float, float]], cfg: LabConfig) -> dict[str, Any]:
    cases_share = [capture_at(curve, a) for a in cfg.rate_curve.area_shares]
    return {
        "area_under": area_under(curve),
        "at": [
            {"area_share": a, "recall": r}
            for a, r in zip(cfg.rate_curve.area_shares, cases_share, strict=True)
        ],
    }


def cell_rows(run: LabRun) -> list[dict[str, Any]]:
    """Una riga per cella: fold, blocco, verità, strato e il punteggio di ogni modello.

    Per FR il punteggio è quello out-of-fold; la colonna ``<modello>_refit``
    è la tabella rifatta su tutte le celle, che non è una prova.
    """
    out: list[dict[str, Any]] = []
    first = run.models[0].cv.held_out
    for i, c in enumerate(run.cells):
        row: dict[str, Any] = {
            "cell_id": c.cell_id,
            "fold": first[i].fold,
            "block": f"{first[i].block[0]}:{first[i].block[1]}",
            "landslide": c.landslide,
            "stratum": c.stratum,
        }
        for m in run.models:
            row[m.name] = m.cv.held_out[i].score
            if m.refit is not None:
                row[f"{m.name}_refit"] = m.refit[i]
        out.append(row)
    return out


# --------------------------------------------------------------------------- report


def _f(v: float | None, digits: int = 3) -> str:
    return "—" if v is None else f"{v:.{digits}f}"


def _ci(e: Mapping[str, Any]) -> str:
    if e["value"] is None:
        return "—"
    return f"{e['value']:.3f} [{_f(e['low'])}; {_f(e['high'])}]"


LIMITS: tuple[str, ...] = (
    "La verità è IFFI e S contiene `iffi_density_500`, costruita dallo stesso inventario: "
    "l'AUC di S e della sola densità IFFI non è indipendente dalle etichette. Il confronto "
    "non dimostra la capacità di prevedere frane non censite.",
    "Una cella senza frana IFFI non è una cella senza frana: dove l'inventario è scarso "
    "le negative contengono frane mai rilevate.",
    "Le curve di successo di FR sono la tabella rifatta su tutte le celle: memoria, non prova. "
    "Si leggono le curve di previsione (out-of-fold).",
    "S e FR non sono probabilità calibrate e non stanno sulla stessa scala: si confrontano "
    "ranghi (AUC, curve, classi di percentile), mai i valori.",
    "Le celle contano come aree uguali (griglia di 1 km): la quota di area è la quota di celle.",
    "Misura soltanto: nessun valore entra nel motore, in landslide.yaml o in un punteggio "
    "pubblico; FR non si promuove senza validazione indipendente (#815).",
)


def render_markdown(data: Mapping[str, Any], *, aoi_id: str, run: str, cfg: LabConfig) -> str:
    lines = [
        f"# Laboratorio di suscettibilità — {aoi_id}",
        "",
        f"Run `{run}`. S di produzione contro frequency ratio (FR) out-of-fold, "
        f"blocchi di {cfg.cv.block_m:g} m, {cfg.cv.folds} fold, margine di "
        f"{cfg.cv.buffer_blocks} blocchi, seme {cfg.cv.seed}; intervalli bootstrap "
        f"dei blocchi al {cfg.bootstrap.level:.0%} ({cfg.bootstrap.resamples} ricampionamenti). "
        "Misura soltanto (#824).",
        "",
        "## Dati",
        "",
        f"Celle {data['cells']}, celle con frana IFFI {data['landslide_cells']}.",
        "",
        "| strato | celle | con frana | quota |",
        "|---|---:|---:|---:|",
    ]
    for s, v in data["strata"].items():
        share = v["landslide_cells"] / v["cells"] if v["cells"] else None
        lines.append(f"| {_STRATUM_IT[s]} | {v['cells']} | {v['landslide_cells']} | {_f(share)} |")
    lines += ["", "Copertura dei fattori di FR (quota di celle con il dato):", ""]
    lines += [f"- `{k}`: {_f(v)}" for k, v in data["coverage"].items()]

    groups = list(next(iter(data["models"].values()))["groups"])
    header = "| modello | " + " | ".join(_STRATUM_IT[g] for g in groups) + " |"
    sep = "|---|" + "---:|" * len(groups)
    lines += ["", "## AUC (out-of-fold per FR) con intervallo", "", header, sep]
    for name, m in data["models"].items():
        cells = " | ".join(_ci(m["groups"][g]["auc"]) for g in groups)
        lines.append(f"| {m['description']} (`{name}`) | {cells} |")
    lines += ["", "## Differenza di AUC da S (stessi ricampionamenti)", "", header, sep]
    for name, m in data["models"].items():
        if name == S_MODEL:
            continue
        cells = " | ".join(_ci(m["groups"][g]["minus_s"]) for g in groups)
        lines.append(f"| `{name}` - S | {cells} |")
    lines += ["", "## PR-AUC e celle senza punteggio", "", header, sep]
    for name, m in data["models"].items():
        cells = " | ".join(
            f"{_f(m['groups'][g]['pr_auc'])} ({m['groups'][g]['unscored']})" for g in groups
        )
        lines.append(f"| `{name}` | {cells} |")

    shares = cfg.rate_curve.area_shares
    lines += [
        "",
        "## Curve di previsione e di successo",
        "",
        "Quota di frane catturate segnalando la quota di celle con il punteggio più alto. "
        "«successo» = FR rifatto su tutte le celle (in-sample).",
        "",
        "| modello | curva | area | " + " | ".join(f"{a:.0%}" for a in shares) + " |",
        "|---|---|---:|" + "---:|" * len(shares),
    ]
    for name, m in data["models"].items():
        for kind, label in (("prediction", "previsione"), ("success", "successo")):
            c = m["rate_curve"].get(kind)
            if c is None:
                continue
            vals = " | ".join(_f(p["recall"]) for p in c["at"])
            lines.append(f"| `{name}` | {label} | {_f(c['area_under'])} | {vals} |")

    lines += [
        "",
        f"## Accordo di classe S / FR ({cfg.agreement.classes} classi di percentile)",
        "",
        "| strato | celle | stessa classe | ±1 classe | kappa pesata | Spearman |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for g, a in data["agreement"].items():
        lines.append(
            f"| {_STRATUM_IT[g]} | {a['cells']} | {_f(a.get('same_class'))} | "
            f"{_f(a.get('within_one_class'))} | {_f(a.get('weighted_kappa'))} | "
            f"{_f(a.get('spearman'))} |"
        )

    lines += [
        "",
        "## Fold di FR",
        "",
        "| fold | AUC | blocchi | addestramento | frane | altre | senza punteggio |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for f in data["models"][FR_MODEL]["folds"]:
        lines.append(
            f"| {f['fold']} | {_f(f['auc'])} | {f['blocks']} | {f['train']} | {f['cases']} | "
            f"{f['controls']} | {f['unscored']} |"
        )

    table = data.get("fr_table")
    if table is not None:
        lines += [
            "",
            "## Tabella FR (ln del rapporto, rifatta su tutte le celle: lettura, non prova)",
            "",
        ]
        for factor, t in table["ln_ratios"].items():
            pairs = ", ".join(f"{c}: {v:+.2f}" for c, v in t.items())
            lines.append(f"- `{factor}`: {pairs or '—'}")

    lines += ["", "## Limiti", ""]
    lines += [f"- {x}" for x in LIMITS]
    return "\n".join(lines) + "\n"


__all__ = [
    "FIXED_MODELS",
    "FR_MODEL",
    "LIMITS",
    "STRATA",
    "S_MODEL",
    "LabCell",
    "LabConfig",
    "LabRun",
    "ModelRun",
    "agreement",
    "area_under",
    "capture_at",
    "cell_rows",
    "classifier",
    "config",
    "config_text",
    "fingerprint",
    "fixed_scores",
    "fr_factors",
    "fr_fit",
    "metrics",
    "parse_config",
    "percentile_classes",
    "pr_auc",
    "production_s",
    "rate_curve",
    "render_markdown",
    "run_id",
    "run_lab",
    "stratum_of",
]
