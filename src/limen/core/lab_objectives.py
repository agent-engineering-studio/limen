"""Gli obiettivi del laboratorio, presi dalle epiche (#345, #712, #713, #714, #850).

Il laboratorio lavora verso traguardi misurabili scritti nelle epiche: quanti
eventi Limen anticipa entro 72 h e con quale carico di allerte. Qui stanno,
puri, il loro schema (``config/lab_objectives.yaml``) e il loro avanzamento:

- :func:`config` legge gli obiettivi, ciascuno con le sue tappe ordinate
  (l'alluvione prima i falsi allarmi, poi il carico, poi il traguardo); ogni
  tappa dice quale comando del laboratorio dà il numero ufficiale, su quali
  chiavi delle sue metriche, con quale soglia e su quale periodo;
- :func:`progress` calcola dalle corse finite, per ogni tappa, l'ultimo valore
  ufficiale, il migliore, la distanza dal traguardo e lo stato;
- :func:`planner_evidence` e :func:`planner_question` danno al planner la
  domanda (testo nostro) e la distanza (solo numeri e chiavi di codice);
- :func:`decider_context` dà al decisore gli obiettivi del soggetto e, per un
  esperimento, l'effetto della sua corsa sulla distanza.

**Non misurato non è zero**: una tappa senza una corsa che misuri tutte le sue
chiavi è ``not_measured``, e la sua distanza è ``None``. Gli obiettivi non
allentano niente: i gate, i tetti e il periodo sigillato restano quelli di
prima, e nessun numero qui entra in un punteggio.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from functools import cache
from importlib import resources
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.command_names import canonical_command
from limen.core.lab import COMANDI, command_hazard, exposure_window

Direction = Literal["at_least", "at_most", "equals"]
#: ``operation``: la produzione, cioè il periodo che vive dopo il congelamento
#: e che nessuna corsa del planner rigioca (controlli di produzione, equivalenza
#: meteo). ``test``: un rigioco tutto dentro il periodo di prova del catalogo
#: della verità (``config/catalogo_verita.yaml``), mai la calibrazione.
Window = Literal["operation", "test"]
Status = Literal["not_measured", "below", "reached"]
ObjectiveHazard = Literal["landslide", "flood", "wildfire", "weather"]

#: Gli id sono chiavi di codice: arrivano al planner e al decisore come tali.
_CODE = re.compile(r"^[a-z0-9_]{1,64}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Criterion(_Strict):
    """Una chiave delle metriche (o un rapporto di due) contro una soglia."""

    id: str
    key: str | None = None
    numerator: str | None = None
    denominator: str | None = None
    #: Una chiave che deve esserci perché il valore sia misurato.
    requires: str | None = None
    direction: Direction
    target: float | str
    #: Un confronto con una corsa di riferimento: le stesse variabili salvo
    #: queste, e senza i parametri della tappa. Il valore è la differenza.
    reference_drops: tuple[str, ...] = ()
    #: Le variabili che la corsa di riferimento deve avere al posto di quelle
    #: tolte: il riferimento è esattamente le variabili della corsa, senza
    #: ``reference_drops``, più queste. Nessun'altra corsa fa da metro.
    reference_parameters: dict[str, str] = Field(default_factory=dict)
    #: Per ``equals``: gli esiti che dicono «non misurato» (un INCONCLUSIVE
    #: non è un NO-GO), letti come ``None``.
    unmeasured: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _well_formed(self) -> Self:
        if not _CODE.match(self.id):
            raise ValueError(f"{self.id!r}: l'id di un criterio è una chiave di codice")
        ratio = self.numerator is not None or self.denominator is not None
        if (self.key is None) == (not ratio) or (
            ratio and (self.numerator is None or self.denominator is None)
        ):
            raise ValueError(f"{self.id}: o `key` o `numerator` e `denominator`, uno dei due")
        if self.direction == "equals":
            if not isinstance(self.target, str) or ratio or self.reference_drops:
                raise ValueError(f"{self.id}: `equals` vuole un testo su una `key`")
            if self.target in self.unmeasured:
                raise ValueError(f"{self.id}: il traguardo non può essere «non misurato»")
        elif isinstance(self.target, str) or not math.isfinite(self.target):
            raise ValueError(f"{self.id}: `{self.direction}` vuole un numero finito")
        elif self.unmeasured:
            raise ValueError(f"{self.id}: `unmeasured` è solo per `equals`")
        if not set(self.reference_parameters) <= set(self.reference_drops):
            raise ValueError(
                f"{self.id}: `reference_parameters` sostituisce solo `reference_drops`"
            )
        return self


class Measurement(_Strict):
    """Il comando del laboratorio che dà il numero ufficiale, e su quali corse."""

    command: str
    #: Le variabili che una corsa deve avere, con questo valore (o uno di
    #: questi). Per ``window: test`` sono **tutte** le sue variabili: una corsa
    #: con una variabile in più (una manopola del planner, un'altra soglia)
    #: non è ufficiale.
    parameters: dict[str, str | tuple[str, ...]] = Field(default_factory=dict)
    window: Window

    @model_validator(mode="after")
    def _known_command(self) -> Self:
        from limen.core.lab_spazio import controlla

        if self.command not in COMANDI or canonical_command(self.command) != self.command:
            raise ValueError(f"{self.command}: non è un comando del laboratorio")
        first = {k: v if isinstance(v, str) else v[0] for k, v in self.parameters.items()}
        errors: list[str] = []
        for k, v in self.parameters.items():
            for alt in (v,) if isinstance(v, str) else v:
                errors += controlla(self.command, {**first, k: alt})
        if errors:
            raise ValueError(f"{self.command}: " + "; ".join(dict.fromkeys(errors)))
        if self.window == "test":
            rule = COMANDI[self.command]
            if rule.window is None or not set(rule.window) <= set(self.parameters):
                raise ValueError(f"{self.command}: una tappa `test` fissa la finestra rigiocata")
        return self


class Stage(_Strict):
    id: str
    title: str
    measurement: Measurement
    criteria: tuple[Criterion, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids(self) -> Self:
        if not _CODE.match(self.id):
            raise ValueError(f"{self.id!r}: l'id di una tappa è una chiave di codice")
        ids = [c.id for c in self.criteria]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{self.id}: criteri ripetuti")
        return self


class Objective(_Strict):
    id: str
    epic: int = Field(gt=0)
    hazard: ObjectiveHazard
    title: str
    #: La frase aggiunta alla domanda del planner del pericolo: testo nostro.
    planner_question: str | None = None
    #: La campagna di ``config/lab_campaigns.yaml`` che lavora verso questo obiettivo.
    campaign: str | None = None
    stages: tuple[Stage, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _ids(self) -> Self:
        if not _CODE.match(self.id):
            raise ValueError(f"{self.id!r}: l'id di un obiettivo è una chiave di codice")
        ids = [s.id for s in self.stages]
        if len(set(ids)) != len(ids):
            raise ValueError(f"{self.id}: tappe ripetute")
        return self


class ObjectivesConfig(_Strict):
    version: int
    objectives: tuple[Objective, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [o.id for o in self.objectives]
        doubles = sorted({i for i in ids if ids.count(i) > 1})
        if doubles:
            raise ValueError(f"obiettivi ripetuti: {', '.join(doubles)}")
        return self

    def by_id(self, objective_id: str) -> Objective:
        return next(o for o in self.objectives if o.id == objective_id)


def read_config(text: str) -> ObjectivesConfig:
    return ObjectivesConfig.model_validate(yaml.safe_load(text))


@cache
def config() -> ObjectivesConfig:
    """Gli obiettivi versionati nel pacchetto."""
    text = resources.files("limen.config").joinpath("lab_objectives.yaml").read_text("utf-8")
    return read_config(text)


# ---------------------------------------------------------------------------
# Le corse e i loro valori
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Run:
    """Una corsa finita del laboratorio, quanto basta per un obiettivo."""

    id: int
    hazard: str | None
    command: str
    parameters: Mapping[str, str]
    arguments: Sequence[str]
    metrics: Mapping[str, Any] | None
    finished_at: datetime | None


def _path(metrics: Mapping[str, Any], dotted: str) -> Any:
    cur: Any = metrics
    for part in dotted.split("."):
        if not isinstance(cur, Mapping):
            return None
        cur = cur.get(part)
    return cur


def _number(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(float(v)):
        return None
    return float(v)


def raw_value(criterion: Criterion, metrics: Mapping[str, Any] | None) -> float | str | None:
    """Il valore di un criterio nelle metriche di una corsa; ``None`` se non misurato."""
    if not metrics:
        return None
    if criterion.requires is not None and _path(metrics, criterion.requires) is None:
        return None
    if criterion.key is not None:
        v = _path(metrics, criterion.key)
        if criterion.direction == "equals":
            return v if isinstance(v, str) and v not in criterion.unmeasured else None
        return _number(v)
    assert criterion.numerator is not None and criterion.denominator is not None
    num = _number(_path(metrics, criterion.numerator))
    den = _number(_path(metrics, criterion.denominator))
    if num is None or den is None or den <= 0:
        return None
    return num / den


def matches(stage: Stage, run: Run) -> bool:
    """La corsa è del comando della tappa e ha le sue variabili."""
    if canonical_command(run.command) != stage.measurement.command:
        return False
    return all(
        run.parameters.get(k) == v if isinstance(v, str) else run.parameters.get(k) in v
        for k, v in stage.measurement.parameters.items()
    )


def official(stage: Stage, run: Run, today: date) -> bool:
    """La corsa conta per il numero ufficiale: comando, variabili e periodo giusti.

    Per un rigioco (``test``) le variabili sono **esattamente** quelle della
    tappa, cioè quelle della voce del programma: una corsa del planner (una
    manopola ``planner: true``, un'altra regione o finestra) non diventa mai
    il numero ufficiale."""
    if not matches(stage, run):
        return False
    if stage.measurement.window == "operation":
        return True
    if set(run.parameters) != set(stage.measurement.parameters):
        return False
    from limen.core.catalogo_verita import configurazione
    from limen.core.models.hazard import HazardType

    hazard = command_hazard(stage.measurement.command, run.hazard, run.arguments)
    if hazard is None:
        return False
    try:
        start, end = configurazione().periodi[HazardType(hazard)]["prova"]
        window = exposure_window(run.command, run.parameters, run.arguments, today)
    except (KeyError, ValueError):
        return False
    return window.starts_on is not None and start <= window.starts_on and window.ends_on <= end


def _reference(stage: Stage, criterion: Criterion, run: Run, runs: Sequence[Run]) -> Run | None:
    """La corsa di riferimento più recente per un criterio relativo.

    Ha esattamente le variabili della corsa senza ``reference_drops``, più
    ``reference_parameters``: un'altra serie (ERA5, «solo misurati») non è il metro."""
    target = {
        **{k: v for k, v in run.parameters.items() if k not in criterion.reference_drops},
        **criterion.reference_parameters,
    }
    for r in runs:
        if r.id == run.id or canonical_command(r.command) != stage.measurement.command:
            continue
        if dict(r.parameters) == target:
            return r
    return None


def value(stage: Stage, criterion: Criterion, run: Run, runs: Sequence[Run]) -> float | str | None:
    """Il valore del criterio per la corsa; relativo al riferimento se il criterio lo chiede."""
    v = raw_value(criterion, run.metrics)
    if not criterion.reference_drops or v is None:
        return v
    ref = _reference(stage, criterion, run, runs)
    r = None if ref is None else raw_value(criterion, ref.metrics)
    if not isinstance(v, float) or not isinstance(r, float):
        return None
    return v - r


def met(criterion: Criterion, v: float | str | None) -> bool | None:
    if v is None:
        return None
    if criterion.direction == "equals":
        return v == criterion.target
    assert isinstance(v, float) and isinstance(criterion.target, float | int)
    t = float(criterion.target)
    return v >= t - 1e-9 if criterion.direction == "at_least" else v <= t + 1e-9


def gap(criterion: Criterion, v: float | str | None) -> float | None:
    """Quanto manca al traguardo, nella sua unità: 0 se raggiunto, ``None`` se non misurato."""
    if v is None or criterion.direction == "equals" or not isinstance(v, float):
        return None
    t = float(criterion.target)
    missing = t - v if criterion.direction == "at_least" else v - t
    return round(max(0.0, missing), 6)


def _better(criterion: Criterion, a: float | str, b: float | str) -> bool:
    if criterion.direction == "equals":
        return a == criterion.target and b != criterion.target
    assert isinstance(a, float) and isinstance(b, float)
    return a > b if criterion.direction == "at_least" else a < b


# ---------------------------------------------------------------------------
# L'avanzamento
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CriterionProgress:
    criterion: Criterion
    latest: float | str | None
    best: float | str | None
    gap: float | None
    met: bool | None

    def as_dict(self) -> dict[str, Any]:
        c = self.criterion
        return {
            "id": c.id,
            "metric": c.key or f"{c.numerator}/{c.denominator}",
            "relative": bool(c.reference_drops),
            "direction": c.direction,
            "target": c.target,
            "latest": self.latest,
            "best": self.best,
            "gap": self.gap,
            "met": self.met,
        }


@dataclass(frozen=True, slots=True)
class StageProgress:
    stage: Stage
    status: Status
    criteria: tuple[CriterionProgress, ...]
    #: La corsa ufficiale più recente che misura tutti i criteri.
    run_id: int | None
    measured_at: datetime | None
    official_runs: int

    def as_dict(self) -> dict[str, Any]:
        m = self.stage.measurement
        return {
            "id": self.stage.id,
            "title": self.stage.title,
            "command": m.command,
            "parameters": dict(m.parameters),
            "window": m.window,
            "status": self.status,
            "run_id": self.run_id,
            "measured_at": None if self.measured_at is None else self.measured_at.isoformat(),
            "official_runs": self.official_runs,
            "criteria": [c.as_dict() for c in self.criteria],
        }


@dataclass(frozen=True, slots=True)
class ObjectiveProgress:
    objective: Objective
    status: Status
    #: La prima tappa non raggiunta (le tappe sono in ordine); ``None`` se tutte.
    current_stage: str | None
    stages: tuple[StageProgress, ...]

    def current(self) -> StageProgress | None:
        return next((s for s in self.stages if s.stage.id == self.current_stage), None)

    def as_dict(self) -> dict[str, Any]:
        o = self.objective
        return {
            "id": o.id,
            "epic": o.epic,
            "hazard": o.hazard,
            "title": o.title,
            "campaign": o.campaign,
            "status": self.status,
            "current_stage": self.current_stage,
            "stages": [s.as_dict() for s in self.stages],
        }


def _newest_first(runs: Iterable[Run]) -> list[Run]:
    def key(r: Run) -> tuple[float, int]:
        return (-math.inf if r.finished_at is None else r.finished_at.timestamp(), r.id)

    return sorted(runs, key=key, reverse=True)


def stage_progress(stage: Stage, runs: Sequence[Run], today: date) -> StageProgress:
    """Pure: una tappa dalle corse finite, le più recenti prima."""
    ordered = _newest_first(runs)
    mine = [r for r in ordered if official(stage, r, today)]
    values = {r.id: [value(stage, c, r, ordered) for c in stage.criteria] for r in mine}
    complete = next((r for r in mine if all(v is not None for v in values[r.id])), None)
    out: list[CriterionProgress] = []
    for i, c in enumerate(stage.criteria):
        seen = [values[r.id][i] for r in mine if values[r.id][i] is not None]
        latest = values[complete.id][i] if complete is not None else (seen[0] if seen else None)
        best: float | str | None = None
        for v in seen:
            assert v is not None
            if best is None or _better(c, v, best):
                best = v
        out.append(CriterionProgress(c, latest, best, gap(c, latest), met(c, latest)))
    if complete is None:
        status: Status = "not_measured"
    else:
        status = "reached" if all(c.met for c in out) else "below"
    return StageProgress(
        stage,
        status,
        tuple(out),
        None if complete is None else complete.id,
        None if complete is None else complete.finished_at,
        len(mine),
    )


def objective_progress(objective: Objective, runs: Sequence[Run], today: date) -> ObjectiveProgress:
    stages = tuple(stage_progress(s, runs, today) for s in objective.stages)
    current = next((s.stage.id for s in stages if s.status != "reached"), None)
    if current is None:
        status: Status = "reached"
    elif all(s.status == "not_measured" for s in stages):
        status = "not_measured"
    else:
        status = "below"
    return ObjectiveProgress(objective, status, current, stages)


def progress(
    runs: Sequence[Run], today: date, cfg: ObjectivesConfig | None = None
) -> list[ObjectiveProgress]:
    """Pure: l'avanzamento di ogni obiettivo dalle corse finite."""
    cfg = cfg or config()
    return [objective_progress(o, runs, today) for o in cfg.objectives]


def commands(cfg: ObjectivesConfig | None = None) -> list[str]:
    """I comandi che danno un numero ufficiale: quelli da leggere nel registro."""
    cfg = cfg or config()
    return sorted({s.measurement.command for o in cfg.objectives for s in o.stages})


async def finished_runs() -> list[Run]:
    """Le corse finite dei comandi degli obiettivi, dal registro (sola lettura)."""
    from limen.data.repos import esperimenti_repo

    return [
        Run(e.id, e.hazard_type, e.comando, e.parametri, e.argomenti, e.metriche, e.finito_at)
        for e in await esperimenti_repo.finished_by_commands(commands())
    ]


async def load_progress(today: date) -> tuple[list[ObjectiveProgress], list[Run]]:
    """L'avanzamento di ogni obiettivo, e le corse da cui viene."""
    runs = await finished_runs()
    return progress(runs, today), runs


# ---------------------------------------------------------------------------
# Planner e decisore: numeri e chiavi di codice, mai testo
# ---------------------------------------------------------------------------


def _numbers_only(stage: StageProgress) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in stage.criteria:
        crit = c.criterion
        row: dict[str, Any] = {
            "metric": crit.id,
            "direction": crit.direction,
            "target": crit.target,
            "current": c.latest,
            "gap": c.gap,
            "met": c.met,
        }
        out.append(row)
    return out


def _for_hazard(items: Sequence[ObjectiveProgress], hazard: str | None) -> list[ObjectiveProgress]:
    return [p for p in items if hazard is not None and p.objective.hazard == hazard]


def planner_question(hazard: str, cfg: ObjectivesConfig | None = None) -> str:
    """Le frasi degli obiettivi del pericolo, da aggiungere alla domanda del planner."""
    cfg = cfg or config()
    return " ".join(
        o.planner_question.strip()
        for o in cfg.objectives
        if o.hazard == hazard and o.planner_question
    )


def planner_evidence(items: Sequence[ObjectiveProgress], hazard: str) -> dict[str, str]:
    """``{"objective:ID": json}``: la tappa corrente di ogni obiettivo del pericolo.

    Solo numeri e chiavi di codice (id, direzione, soglia, valore, distanza):
    né titoli, né corse, né finestre. Le corse restano quelle di
    :func:`limen.core.lab_planner.evidence_of`, fuori dal periodo sigillato."""
    out: dict[str, str] = {}
    for p in _for_hazard(items, hazard):
        cur = p.current()
        out[f"objective:{p.objective.id}"] = json.dumps(
            {
                "epic": p.objective.epic,
                "status": p.status,
                "stage": None if cur is None else cur.stage.id,
                "stage_index": None if cur is None else p.objective.stages.index(cur.stage) + 1,
                "stages": len(p.objective.stages),
                "criteria": [] if cur is None else _numbers_only(cur),
            },
            sort_keys=True,
        )
    return out


def decider_context(
    items: Sequence[ObjectiveProgress],
    hazard: str | None,
    run: Run | None = None,
    runs: Sequence[Run] = (),
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Gli obiettivi del soggetto, in numeri; per un esperimento, l'effetto della sua corsa.

    Per ogni tappa che la corsa misura (stesso comando e variabili): il valore
    della corsa, la distanza che avrebbe e se conta per il numero ufficiale
    (``official``: periodo giusto). Una corsa di calibrazione mostra la
    direzione, non sposta il numero ufficiale."""
    chosen = list(_for_hazard(items, hazard))
    if run is not None:
        chosen += [
            p for p in items if p not in chosen and any(matches(s.stage, run) for s in p.stages)
        ]
    ordered = _newest_first([*runs, *([] if run is None else [run])])
    out: list[dict[str, Any]] = []
    for p in chosen:
        cur = p.current()
        entry: dict[str, Any] = {
            "objective": p.objective.id,
            "epic": p.objective.epic,
            "status": p.status,
            "stage": None if cur is None else cur.stage.id,
            "criteria": [] if cur is None else _numbers_only(cur),
        }
        if run is not None:
            effects: list[dict[str, Any]] = []
            for s in p.stages:
                if not matches(s.stage, run):
                    continue
                for c, cp in zip(s.stage.criteria, s.criteria, strict=True):
                    v = value(s.stage, c, run, ordered)
                    effects.append(
                        {
                            "stage": s.stage.id,
                            "metric": c.id,
                            "run_value": v,
                            "run_gap": gap(c, v),
                            "official_gap": cp.gap,
                            "official": official(s.stage, run, today or date.today()),
                        }
                    )
            entry["run_effect"] = effects
        out.append(entry)
    return out


__all__ = [
    "Criterion",
    "CriterionProgress",
    "Measurement",
    "Objective",
    "ObjectiveProgress",
    "ObjectivesConfig",
    "Run",
    "Stage",
    "StageProgress",
    "commands",
    "config",
    "decider_context",
    "finished_runs",
    "gap",
    "load_progress",
    "matches",
    "met",
    "objective_progress",
    "official",
    "planner_evidence",
    "planner_question",
    "progress",
    "raw_value",
    "read_config",
    "stage_progress",
    "value",
]
