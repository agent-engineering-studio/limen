"""Ricerca vincolata della regola d'allerta sulle serie comune-giorno (#872).

Puro: nessun database, nessun file. Riceve le serie di un motore, gli eventi
veri e i giorni di calibrazione, e costruisce l'evaluator che
``limen_ml.optimize`` interroga. Solo giorni ed eventi di **calibrazione**: il
periodo di prova e quello sigillato (#873) non entrano mai, quindi nessun
risultato della ricerca porta informazione dalla prova.

Per ogni regola candidata la soglia la sceglie il carico (``soglia_calibrata``,
senza etichette); poi si misura sugli eventi di calibrazione:

- obiettivo: la recall con anticipo dimostrato (``lead_recall``), e il
  carico per il fronte di Pareto;
- vincoli: carico ≤ ``carico_massimo`` (esatto), campione di almeno
  ``min_events`` eventi giudicabili da ``min_episodes`` episodi, gli stessi
  comuni-giorno non misurati del baseline, nessuna regione che perde più di
  ``subgroup_margin`` rispetto alla regola di oggi.

Un campione piccolo o una soglia non calcolabile danno ``None``
(*non valutabile*), mai zero e mai un passaggio.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from importlib import resources
from typing import Any, Literal

import yaml
from limen_ml import optimize as op
from pydantic import BaseModel, ConfigDict, Field, field_validator

from limen.core import benchmark as bm
from limen.core.parameter_promotion import PUBLIC_AGGREGATIONS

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

    @field_validator("space")
    @classmethod
    def _only_public(cls, v: dict[str, Any]) -> dict[str, Any]:
        # Cercare una regola che check_limits rifiuterebbe è budget sprecato (R38).
        if extra := set(v.get("aggregation", [])) - PUBLIC_AGGREGATIONS:
            raise ValueError(
                f"aggregation {sorted(extra)} non cercabile: solo {sorted(PUBLIC_AGGREGATIONS)}"
            )
        return v

    def search_space(self) -> op.SearchSpace:
        """Lo spazio della ricerca. Con una sola aggregazione ammessa la scelta
        non è un parametro: i candidati non la portano e :func:`complete` la
        rimette dal baseline."""
        w = self.space["window_days"]
        d = _Range.model_validate(self.space["decay"])
        aggregations = tuple(self.space["aggregation"])
        choice: tuple[op.Param, ...] = (
            (op.ChoiceParam("aggregation", aggregations),) if len(aggregations) > 1 else ()
        )
        return op.SearchSpace(
            (
                *choice,
                op.IntParam("window_days", int(w["low"]), int(w["high"])),
                op.FloatParam("decay", d.low, d.high, grid_points=d.grid_points),
            )
        )


@cache
def search_config() -> SearchConfig:
    testo = resources.files("limen.config").joinpath("alert_rule_search.yaml").read_text("utf-8")
    return SearchConfig.model_validate(yaml.safe_load(testo))


def complete(candidate: Mapping[str, op.Value]) -> dict[str, op.Value]:
    """Il candidato come regola intera: un parametro che lo spazio non cerca
    resta quello di oggi (``BASELINE``)."""
    return {**BASELINE, **candidate}


def _used(agg: str) -> tuple[str, ...]:
    """I parametri che l'aggregazione legge davvero."""
    if agg in ("max", "mean"):
        return ("aggregation", "window_days")
    if agg == "ewma":
        return ("aggregation", "decay")
    return ("aggregation",)


def normalize(rule: Mapping[str, op.Value]) -> dict[str, op.Value]:
    """La regola senza i parametri che non usa: due candidati uguali in sostanza
    hanno la stessa chiave, e la ricerca non li paga due volte."""
    agg = str(rule["aggregation"])
    out: dict[str, op.Value] = {"aggregation": agg, "window_days": 1, "decay": 0.0}
    if "window_days" in _used(agg):
        out["window_days"] = int(rule["window_days"])
    if "decay" in _used(agg):
        out["decay"] = float(rule["decay"])
    return out


def canonical(candidate: Mapping[str, op.Value]) -> dict[str, op.Value]:
    """La regola intera da proporre: i parametri che l'aggregazione non legge
    tornano quelli di oggi (``BASELINE``), così una proposta `day` non porta
    finestra e peso estratti a caso dalla ricerca."""
    rule = complete(candidate)
    return complete({k: rule[k] for k in _used(str(rule["aggregation"]))})


def apply_rule(
    series: bm.Serie, rule: Mapping[str, op.Value]
) -> dict[str, dict[date, float | None]]:
    """La serie trasformata dalla regola, causale: il giorno d legge d e i giorni prima.

    Un giorno grezzo non misurato resta non misurato con ogni regola: una
    regola non riempie i buchi col passato, così misurabilità, eventi
    verificabili e anticipo restano quelli della serie grezza e ogni
    candidato si confronta col baseline sugli stessi eventi. ``ewma`` riparte
    dopo ogni giorno non misurato o mancante: lo stato non attraversa un buco.
    """
    agg = str(rule["aggregation"])
    window = int(rule["window_days"])
    decay = float(rule["decay"])
    out: dict[str, dict[date, float | None]] = {}
    for comune, per_day in series.items():
        days = sorted(per_day)
        dest: dict[date, float | None] = {}
        if agg == "ewma":
            state: float | None = None
            previous: date | None = None
            for g in days:
                v = per_day[g]
                if v is None or (previous is not None and (g - previous).days > 1):
                    state = None
                if v is not None:
                    state = v if state is None else decay * v + (1 - decay) * state
                dest[g] = None if v is None else state
                previous = g
        else:
            span = 1 if agg == "day" else window
            for g in days:
                if per_day[g] is None:
                    dest[g] = None
                    continue
                values = [
                    x for k in range(span) if (x := per_day.get(g - timedelta(days=k))) is not None
                ]
                dest[g] = sum(values) / len(values) if agg == "mean" else max(values)
        out[comune] = dest
    return out


@dataclass(frozen=True, slots=True)
class RuleReading:
    """Una regola letta sulla calibrazione."""

    rule: Mapping[str, op.Value]
    cutoff: float | None
    evaluation: bm.Valutazione | None
    unmeasured: int

    @property
    def lead_recall(self) -> float | None:
        """La recall con anticipo dimostrato: colti prima del giorno D su giudicabili."""
        v = self.evaluation
        if v is None or not v.verificabili_certi:
            return None
        return v.colti_certi / v.verificabili_certi


def read_rule(
    series: bm.Serie,
    rule: Mapping[str, op.Value],
    events: Sequence[bm.EventoVero],
    calibration: Sequence[date],
    p: bm.Protocollo,
    all_events: Sequence[bm.EventoVero] | None = None,
) -> RuleReading:
    transformed = apply_rule(series, rule)
    days = set(calibration)
    unmeasured = sum(
        1 for pg in transformed.values() for g, v in pg.items() if g in days and v is None
    )
    budget = bm.soglia_calibrata(transformed, calibration, p.carico_massimo)
    # Una soglia infinita è una misura (non accende niente: recall zero), non
    # una soglia mancante; manca solo senza giorni di calibrazione misurati.
    if budget is None or budget.cutoff is None:
        return RuleReading(rule, None, None, unmeasured)
    v = bm.valuta(transformed, events, budget.cutoff, calibration, p.finestra_giorni, all_events)
    return RuleReading(rule, budget.cutoff, v, unmeasured)


def judged(v: bm.Valutazione) -> list[bm.EsitoEvento]:
    """Gli eventi giudicabili con anticipo: misurati nella finestra prima del giorno D."""
    return [e for e in v.esiti if e.esito != "non_verificabile" and e.anticipo_misurabile]


def _enough(v: bm.Valutazione, p: bm.Protocollo) -> bool:
    """Il campione del gate: ``min_events`` eventi giudicabili da ``min_episodes`` episodi."""
    judged_events = judged(v)
    return (
        len(judged_events) >= p.min_events
        and len({e.evento.episodio for e in judged_events}) >= p.min_episodes
    )


def make_evaluator(
    series: bm.Serie,
    events: Sequence[bm.EventoVero],
    calibration: Sequence[date],
    p: bm.Protocollo,
    all_events: Sequence[bm.EventoVero] | None = None,
) -> tuple[op.Evaluator, RuleReading]:
    """L'evaluator della ricerca e la lettura del baseline (la regola di oggi).

    Le valutazioni sono in cache sulla regola normalizzata."""
    baseline = read_rule(series, BASELINE, events, calibration, p, all_events)
    base_regions = (
        bm.per_gruppo(baseline.evaluation.esiti, "regione", certi=True)
        if baseline.evaluation
        else {}
    )
    memo: dict[tuple[tuple[str, op.Value], ...], op.Evaluation] = {}

    def measure(rule: Mapping[str, op.Value]) -> op.Evaluation:
        r = read_rule(series, rule, events, calibration, p, all_events)
        v = r.evaluation
        if v is None:
            return op.Evaluation(
                constraints={"calibrated_cutoff": None},
                reason="nessuna soglia calcolabile sui giorni di calibrazione",
            )
        constraints: dict[str, bool | None] = {
            "load": None if v.carico is None else v.carico <= p.carico_massimo + 1e-9,
            "sample": True if _enough(v, p) else None,
            # Per costruzione le regole non riempiono i buchi: se questo cade,
            # apply_rule ha smesso di rispettare il non misurato.
            "missingness": r.unmeasured == baseline.unmeasured,
        }
        if baseline.evaluation is None:
            constraints["subgroups"] = None
        else:
            new = bm.per_gruppo(v.esiti, "regione", certi=True)
            constraints["subgroups"] = not [
                reg
                for reg in base_regions.keys() & new.keys()
                if min(base_regions[reg][1], new[reg][1]) >= p.min_subgroup_events
                and new[reg][0] / new[reg][1]
                < base_regions[reg][0] / base_regions[reg][1] - p.subgroup_margin
            ]
        objectives: dict[str, float] = {}
        if r.lead_recall is not None and v.carico is not None:
            objectives = {"lead_recall": r.lead_recall, "load": v.carico}
        return op.Evaluation(
            objectives=objectives,
            constraints=constraints,
            details={
                "cutoff": r.cutoff,
                "judged_with_lead": v.verificabili_certi,
                "caught_with_lead": v.colti_certi,
            },
        )

    def evaluate(candidate: Mapping[str, op.Value]) -> op.Evaluation:
        rule = normalize(complete(candidate))
        key = tuple(sorted(rule.items()))
        if key not in memo:
            memo[key] = measure(rule)
        return memo[key]

    return evaluate, baseline


OBJECTIVES: tuple[op.Objective, ...] = (
    op.Objective("lead_recall", "maximize"),
    op.Objective("load", "minimize"),
)


def episode_folds(events: Sequence[bm.EventoVero], k: int) -> list[set[str]]:
    """Gli episodi divisi in ``k`` gruppi a rotazione, in ordine di nome: deterministico."""
    names = sorted({e.episodio for e in events})
    return [set(names[i::k]) for i in range(k)]


def fold_recalls(
    series: bm.Serie,
    rule: Mapping[str, op.Value],
    events: Sequence[bm.EventoVero],
    calibration: Sequence[date],
    p: bm.Protocollo,
    folds: Sequence[set[str]],
    all_events: Sequence[bm.EventoVero] | None = None,
) -> list[float | None]:
    """La recall con anticipo dimostrato della regola su ogni fold di episodi.

    La soglia resta quella scelta su tutta la calibrazione (non usa etichette):
    i fold dicono solo se la recall regge su episodi diversi."""
    return [
        read_rule(
            series, rule, [e for e in events if e.episodio in f], calibration, p, all_events
        ).lead_recall
        for f in folds
    ]


def gate_on_test(
    series: bm.Serie,
    rule: Mapping[str, op.Value],
    test_events: Sequence[bm.EventoVero],
    calibration: Sequence[date],
    test: Sequence[date],
    public_cutoff: float,
    p: bm.Protocollo,
    all_events: Sequence[bm.EventoVero] | None = None,
) -> dict[str, Any]:
    """Il gate del benchmark (#873) della regola contro quella di oggi, sui giorni di prova.

    Le due serie vengono dalla stessa grezza, quindi la differenza è appaiata.
    È la prova che una proposta porta con sé (#880): la ricerca ha visto solo la
    calibrazione, la prova si guarda una volta, qui."""
    base = bm.leggi(
        "oggi",
        apply_rule(series, BASELINE),
        test_events,
        calibration,
        test,
        public_cutoff,
        p,
        all_events,
    )
    new = bm.leggi(
        "regola",
        apply_rule(series, rule),
        test_events,
        calibration,
        test,
        public_cutoff,
        p,
        all_events,
    )
    if base.a_carico is None or new.a_carico is None:
        diff = bm.Intervallo(None, None, None)
    else:
        diff = bm.differenza_appaiata(base.a_carico.esiti, new.a_carico.esiti, p)
    verdict = bm.gate(base, new, diff, p)
    return {
        "outcome": verdict.outcome,
        "checks": dict(verdict.checks),
        "difference": bm.intervallo(diff),
        "lead_recall_today": bm.intervallo(base.recall_certa_a_carico),
        "lead_recall_rule": bm.intervallo(new.recall_certa_a_carico),
        "load_rule": new.a_carico.carico if new.a_carico else None,
        # La soglia con cui il gate ha letto la regola (calibrata sul carico,
        # sui soli giorni di calibrazione): è quella che la proposta porta con sé.
        # Una soglia infinita (non accende niente) non è una soglia da proporre.
        "cutoff_rule": None
        if new.soglia_calibrata is None or math.isinf(new.soglia_calibrata)
        else new.soglia_calibrata,
    }


__all__ = [
    "BASELINE",
    "OBJECTIVES",
    "Aggregation",
    "RuleReading",
    "SearchConfig",
    "apply_rule",
    "episode_folds",
    "fold_recalls",
    "gate_on_test",
    "judged",
    "make_evaluator",
    "normalize",
    "read_rule",
    "search_config",
]
