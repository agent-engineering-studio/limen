"""Ricerca vincolata della regola d'allerta sulle serie comune-giorno (#872).

Puro: nessun database, nessun file. Riceve le serie di un motore, gli eventi
veri e i giorni di calibrazione, e costruisce l'evaluator che
``limen_ml.optimize`` interroga. Solo giorni ed eventi di **calibrazione**: il
periodo di prova e quello sigillato (#873) non entrano mai, quindi nessun
risultato della ricerca porta informazione dalla prova.

Per ogni regola candidata la soglia la sceglie il carico (``soglia_calibrata``,
senza etichette); poi si misura sugli eventi di calibrazione:

- obiettivo: la recall con anticipo dimostrato (``colti_certi /
  verificabili_certi``), e il carico per il fronte di Pareto;
- vincoli: carico ≤ ``carico_massimo`` (esatto), campione di almeno
  ``min_events`` eventi giudicabili, comuni-giorno non misurati non più del
  baseline, nessuna regione che perde più di ``subgroup_margin`` rispetto
  alla regola di oggi.

Un campione piccolo o una soglia non calcolabile danno ``None``
(*non valutabile*), mai zero e mai un passaggio.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from limen_ml import optimize as op
from pydantic import BaseModel, ConfigDict, Field

from limen.core import benchmark as bm

Aggregation = Literal["day", "max", "mean", "ewma"]
BASELINE: dict[str, op.Value] = {"aggregation": "day", "window_days": 1, "decay": 0.5}


class _Range(BaseModel):
    model_config = ConfigDict(extra="forbid")
    low: float
    high: float
    grid_points: int = Field(default=op.DEFAULT_GRID_POINTS, ge=2)


class SearchConfig(BaseModel):
    """``config/alert_rule_search.yaml``."""

    model_config = ConfigDict(extra="forbid")
    space: dict[str, Any]
    sampler: op.SamplerName
    budget: int = Field(ge=1)
    seed: int
    compare_seeds: list[int] = Field(min_length=1)
    episode_folds: int = Field(ge=2)

    def search_space(self) -> op.SearchSpace:
        w = self.space["window_days"]
        d = _Range.model_validate(self.space["decay"])
        return op.SearchSpace(
            (
                op.ChoiceParam("aggregation", tuple(self.space["aggregation"])),
                op.IntParam("window_days", int(w["low"]), int(w["high"])),
                op.FloatParam("decay", d.low, d.high, grid_points=d.grid_points),
            )
        )


@cache
def search_config() -> SearchConfig:
    testo = resources.files("limen.config").joinpath("alert_rule_search.yaml").read_text("utf-8")
    return SearchConfig.model_validate(yaml.safe_load(testo))


def apply_rule(
    serie: bm.Serie, rule: Mapping[str, op.Value]
) -> dict[str, dict[date, float | None]]:
    """La serie trasformata dalla regola, causale: il giorno d legge d e i giorni prima."""
    agg = str(rule["aggregation"])
    window = int(rule["window_days"])
    decay = float(rule["decay"])
    out: dict[str, dict[date, float | None]] = {}
    for comune, per_giorno in serie.items():
        giorni = sorted(per_giorno)
        dest: dict[date, float | None] = {}
        if agg == "ewma":
            stato: float | None = None
            precedente: date | None = None
            for g in giorni:
                v = per_giorno[g]
                if precedente is not None and (g - precedente).days > 1:
                    stato = None  # un buco nelle date non si attraversa
                if v is not None:
                    stato = v if stato is None else decay * v + (1 - decay) * stato
                dest[g] = stato
                precedente = g
        else:
            span = 1 if agg == "day" else window
            for g in giorni:
                vals = [
                    x
                    for k in range(span)
                    if (x := per_giorno.get(g - timedelta(days=k))) is not None
                ]
                if not vals:
                    dest[g] = None
                elif agg == "mean":
                    dest[g] = sum(vals) / len(vals)
                else:
                    dest[g] = max(vals)
        out[comune] = dest
    return out


@dataclass(frozen=True, slots=True)
class RuleReading:
    """Una regola letta sulla calibrazione."""

    rule: Mapping[str, op.Value]
    cutoff: float | None
    valutazione: bm.Valutazione | None
    unmeasured: int

    @property
    def recall_certa(self) -> float | None:
        v = self.valutazione
        if v is None or not v.verificabili_certi:
            return None
        return v.colti_certi / v.verificabili_certi


def read_rule(
    serie: bm.Serie,
    rule: Mapping[str, op.Value],
    eventi: Sequence[bm.EventoVero],
    calibrazione: Sequence[date],
    p: bm.Protocollo,
    tutti: Sequence[bm.EventoVero] | None = None,
) -> RuleReading:
    trasformata = apply_rule(serie, rule)
    giorni = set(calibrazione)
    unmeasured = sum(
        1 for pg in trasformata.values() for g, v in pg.items() if g in giorni and v is None
    )
    budget = bm.soglia_calibrata(trasformata, calibrazione, p.carico_massimo)
    # Una soglia infinita è una misura (non accende niente: recall zero), non
    # una soglia mancante; manca solo senza giorni di calibrazione misurati.
    if budget is None or budget.cutoff is None:
        return RuleReading(rule, None, None, unmeasured)
    v = bm.valuta(trasformata, eventi, budget.cutoff, calibrazione, p.finestra_giorni, tutti)
    return RuleReading(rule, budget.cutoff, v, unmeasured)


def _region_recall(v: bm.Valutazione) -> dict[str, tuple[int, int]]:
    return bm.per_gruppo(v.esiti, "regione", certi=True)


def make_evaluator(
    serie: bm.Serie,
    eventi: Sequence[bm.EventoVero],
    calibrazione: Sequence[date],
    p: bm.Protocollo,
    tutti: Sequence[bm.EventoVero] | None = None,
) -> tuple[op.Evaluator, RuleReading]:
    """L'evaluator della ricerca e la lettura del baseline (la regola di oggi)."""
    baseline = read_rule(serie, BASELINE, eventi, calibrazione, p, tutti)
    base_regions = _region_recall(baseline.valutazione) if baseline.valutazione else {}

    def evaluate(candidate: Mapping[str, op.Value]) -> op.Evaluation:
        r = read_rule(serie, candidate, eventi, calibrazione, p, tutti)
        v = r.valutazione
        if v is None:
            return op.Evaluation(
                constraints={"calibrated_cutoff": None},
                reason="nessuna soglia calcolabile sui giorni di calibrazione",
            )
        constraints: dict[str, bool | None] = {
            "load": None if v.carico is None else v.carico <= p.carico_massimo + 1e-9,
            "sample": True if v.verificabili_certi >= p.min_events else None,
            "missingness": r.unmeasured <= baseline.unmeasured,
        }
        if baseline.valutazione is None:
            constraints["subgroups"] = None
        else:
            new = _region_recall(v)
            constraints["subgroups"] = not [
                reg
                for reg in base_regions.keys() & new.keys()
                if min(base_regions[reg][1], new[reg][1]) >= p.min_subgroup_events
                and new[reg][0] / new[reg][1]
                < base_regions[reg][0] / base_regions[reg][1] - p.subgroup_margin
            ]
        objectives: dict[str, float] = {}
        if r.recall_certa is not None and v.carico is not None:
            objectives = {"recall_certa": r.recall_certa, "load": v.carico}
        return op.Evaluation(
            objectives=objectives,
            constraints=constraints,
            details={
                "cutoff": r.cutoff,
                "verificabili_certi": v.verificabili_certi,
                "colti_certi": v.colti_certi,
            },
        )

    return evaluate, baseline


OBJECTIVES: tuple[op.Objective, ...] = (
    op.Objective("recall_certa", "maximize"),
    op.Objective("load", "minimize"),
)


def episode_folds(eventi: Sequence[bm.EventoVero], k: int) -> list[set[str]]:
    """Gli episodi divisi in ``k`` gruppi a rotazione, in ordine di nome: deterministico."""
    nomi = sorted({e.episodio for e in eventi})
    return [set(nomi[i::k]) for i in range(k)]


def fold_recalls(
    serie: bm.Serie,
    rule: Mapping[str, op.Value],
    eventi: Sequence[bm.EventoVero],
    calibrazione: Sequence[date],
    p: bm.Protocollo,
    folds: Sequence[set[str]],
    tutti: Sequence[bm.EventoVero] | None = None,
) -> list[float | None]:
    """La recall con anticipo dimostrato della regola su ogni fold di episodi.

    La soglia resta quella scelta su tutta la calibrazione (non usa etichette):
    i fold dicono solo se la recall regge su episodi diversi."""
    out: list[float | None] = []
    for f in folds:
        r = read_rule(serie, rule, [e for e in eventi if e.episodio in f], calibrazione, p, tutti)
        out.append(r.recall_certa)
    return out


__all__ = [
    "BASELINE",
    "OBJECTIVES",
    "Aggregation",
    "RuleReading",
    "SearchConfig",
    "apply_rule",
    "episode_folds",
    "fold_recalls",
    "make_evaluator",
    "read_rule",
    "search_config",
]
