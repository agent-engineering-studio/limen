"""Il planner del laboratorio, la parte pura (#870 parte 2).

- :func:`evidence_of`: la proiezione in sola lettura degli esperimenti finiti
  che il modello riceve come prove. Solo numeri e i parametri della corsa;
  mai nome, descrizione, report o errore (testo libero, dove un'istruzione
  potrebbe nascondersi), mai una corsa che tocca il periodo sigillato.
- :func:`baseline_plan`: la baseline senza AI, lo stesso contratto del
  modello. Un passo alla volta su ogni manopola del planner, sull'ultimo anno
  intero dello scope, per ogni regione: serve al confronto, non a vincere.
- :func:`breaker_open`: il circuit breaker sulle sessioni del modello.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from limen_agents.research import (
    Evidence,
    ExperimentRequest,
    Hypothesis,
    ResearchOutcome,
    ResearchPlan,
    Scope,
)

from limen.core.lab import exposure_window
from limen.core.lab_broker import PlannerPolicy, kinds_for, last_day_before
from limen.core.lab_spazio import NumberVar, controlla, space

if TYPE_CHECKING:
    from limen.core.lab_objectives import Run

#: Il ``modello`` delle proposte della baseline in ``lab_proposte``.
BASELINE = "baseline"

#: Le chiavi delle metriche che il modello può leggere: nomi di codice, mai testo.
_METRIC_KEY = re.compile(r"^[a-z0-9_]{1,64}$")


@dataclass(frozen=True, slots=True)
class FinishedRun:
    """Quello che il planner legge di un esperimento finito."""

    id: int
    hazard: str | None
    comando: str
    parametri: Mapping[str, str]
    argomenti: Sequence[str]
    metriche: Mapping[str, Any] | None


def _numbers(obj: Mapping[str, Any], prefix: str = "", depth: int = 0) -> dict[str, float]:
    """Le foglie numeriche finite di un dizionario, fino a tre livelli; niente testo."""
    out: dict[str, float] = {}
    for k, v in obj.items():
        if not isinstance(k, str) or not _METRIC_KEY.match(k):
            continue
        key = f"{prefix}{k}"
        if isinstance(v, bool):
            continue
        if isinstance(v, int | float) and math.isfinite(float(v)):
            out[key] = round(float(v), 4)
        elif isinstance(v, Mapping) and depth < 2:
            out.update(_numbers(v, f"{key}.", depth + 1))
    return out


def evidence_of(
    runs: Iterable[FinishedRun],
    *,
    hazard: str,
    sealed_from: date | None,
    today: date,
    p: PlannerPolicy,
) -> dict[str, str]:
    """``{"esperimento:ID": json}`` per le corse finite del pericolo, le più recenti prima."""
    comandi = set(kinds_for(hazard, p).values())
    out: dict[str, str] = {}
    for r in sorted(runs, key=lambda x: -x.id):
        if len(out) >= p.planner.evidence_limit:
            break
        if r.comando not in comandi or r.hazard not in (None, hazard) or not r.metriche:
            continue
        if controlla(r.comando, r.parametri):
            # Una riga scritta fuori da `valida` (vecchia, o a mano): i suoi
            # valori non sono garantiti, e non arrivano al modello.
            continue
        try:
            finestra = exposure_window(r.comando, r.parametri, r.argomenti, today)
        except ValueError:
            continue
        # Lo stesso margine del broker: una fine «giorno prima, 23:00Z» è già
        # la mezzanotte italiana del primo giorno sigillato.
        if sealed_from is not None and finestra.ends_on > last_day_before(sealed_from):
            continue
        variabili = space().commands[r.comando].variables
        parametri = {
            k: v
            for k, v in r.parametri.items()
            if k in variabili and (variabili[k].planner or k == _aoi(r.comando))
        }
        out[f"esperimento:{r.id}"] = json.dumps(
            {
                "kind": r.comando,
                "period": [
                    None if finestra.starts_on is None else finestra.starts_on.isoformat(),
                    finestra.ends_on.isoformat(),
                ],
                "parameters": parametri,
                "metrics": _numbers(r.metriche),
            },
            sort_keys=True,
        )
    return out


def question_for(hazard: str, p: PlannerPolicy) -> str:
    """La domanda del pericolo e la frase dei suoi obiettivi: testo nostro, dalla configurazione."""
    from limen.core.lab_objectives import planner_question

    parts = (p.planner.questions.get(hazard, "").strip(), planner_question(hazard))
    return " ".join(x for x in parts if x)


def visible_to_planner(runs: Iterable[Run], *, sealed_from: date | None, today: date) -> list[Run]:
    """Le corse che il planner può vedere: rigiochi finiti entro il giorno prima del sigillo.

    Lo stesso taglio di :func:`evidence_of`. Una corsa senza finestra rigiocata
    (verifica di produzione, equivalenza meteo: leggono fino a oggi) resta
    **sempre** fuori, sigillo o no: il suo valore va al cruscotto, all'API e al
    decisore, mai al planner, nemmeno aggregato."""
    out: list[Run] = []
    for r in runs:
        try:
            finestra = exposure_window(r.command, r.parameters, r.arguments, today)
        except (KeyError, ValueError):
            continue
        if not finestra.tuning:
            continue
        if sealed_from is None or finestra.ends_on <= last_day_before(sealed_from):
            out.append(r)
    return out


def with_objectives(
    evidence: Mapping[str, str],
    runs: Iterable[Run],
    hazard: str,
    *,
    sealed_from: date | None,
    today: date,
) -> dict[str, str]:
    """Le prove delle corse più la distanza dagli obiettivi del pericolo (solo numeri).

    Valore e distanza vengono **solo** dalle corse di :func:`visible_to_planner`:
    senza corse visibili la tappa è ``not_measured`` e il valore ``None``. Degli
    obiettivi arrivano id, metrica, direzione, soglia, valore e distanza della
    tappa corrente, senza corse né finestre."""
    from limen.core.lab_objectives import planner_evidence, progress

    visible = visible_to_planner(runs, sealed_from=sealed_from, today=today)
    return {**evidence, **planner_evidence(progress(visible, today), hazard)}


def _aoi(comando: str) -> str | None:
    from limen.core.lab import COMANDI

    return COMANDI[comando].aoi


def _grid(v: NumberVar) -> list[float]:
    """Basso, medio (sul passo) e alto di una manopola."""
    lo, hi = v.low, v.high
    mid = (lo + hi) / 2
    if v.step:
        mid = lo + round((mid - lo) / v.step) * v.step
    return sorted({round(lo, 6), round(mid, 6), round(hi, 6)})


def baseline_plan(scope: Scope, p: PlannerPolicy) -> ResearchOutcome:
    """La baseline senza AI: un passo alla volta su ogni manopola, l'ultimo anno intero."""
    year_end = date(scope.end.year, 12, 31)
    if year_end > scope.end:
        year_end = date(scope.end.year - 1, 12, 31)
    start = date(year_end.year, 1, 1)
    requests: list[ExperimentRequest] = []
    hypotheses: list[Hypothesis] = []
    if start < scope.start:
        return ResearchOutcome(ResearchPlan((), ()), (), "one_call", 0, False)
    kinds = kinds_for(scope.hazard, p)
    for kind in sorted(scope.kinds):
        variabili = space().commands[kinds[kind]].variables
        for name in sorted(scope.parameters):
            v = variabili.get(name)
            if not isinstance(v, NumberVar):
                continue
            hid = f"baseline-{name.lower()}"
            hypotheses.append(
                Hypothesis(
                    hid,
                    f"Un passo su {name} cambia la misura",
                    "griglia fissa, senza ipotesi",
                    "le metriche non cambiano fra i valori",
                    (Evidence("baseline", "griglia deterministica"),),
                )
            )
            for region in sorted(scope.regions):
                for x in _grid(v):
                    requests.append(
                        ExperimentRequest(
                            scope.hazard, kind, region, start, year_end, {name: x}, hid, ()
                        )
                    )
    return ResearchOutcome(
        ResearchPlan(tuple(hypotheses), ()), tuple(requests), "one_call", 0, False
    )


@dataclass(frozen=True, slots=True)
class Session:
    """Una sessione passata del planner, per il circuit breaker."""

    recorded_at: datetime
    outcome: str  # ok | fallback | call_error | skipped


def breaker_open(sessions: Sequence[Session], now: datetime, p: PlannerPolicy) -> bool:
    """Aperto se le ultime ``failures`` sessioni del modello sono fallite per la chiamata,
    e l'ultima è più recente di ``cooldown_hours``. Le sessioni saltate non contano."""
    b = p.planner.breaker
    vere = [s for s in sorted(sessions, key=lambda s: s.recorded_at) if s.outcome != "skipped"]
    ultime = vere[-b.failures :]
    if len(ultime) < b.failures or any(s.outcome != "call_error" for s in ultime):
        return False
    return now - ultime[-1].recorded_at < timedelta(hours=b.cooldown_hours)


def session_outcome(outcome: ResearchOutcome) -> str:
    """``ok``, ``fallback`` (il contratto) o ``call_error`` (fornitore, budget, rete)."""
    if not outcome.fell_back:
        return "ok"
    if any(
        e.startswith(("call ", "tool loop"))
        or (e.startswith("repair:") and "ContractError" not in e)
        for e in outcome.errors
    ):
        return "call_error"
    return "fallback"


__all__ = [
    "BASELINE",
    "FinishedRun",
    "Session",
    "baseline_plan",
    "breaker_open",
    "evidence_of",
    "question_for",
    "session_outcome",
    "visible_to_planner",
    "with_objectives",
]
