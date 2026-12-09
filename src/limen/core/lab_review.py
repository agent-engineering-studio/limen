"""Il revisore scientifico del laboratorio (#877): una checklist deterministica.

Una misura finita si legge solo se porta con sé ciò che serve a leggerla: il
tasso di base accanto al tasso di successo, lo split dichiarato, il periodo
sigillato intatto, numerosità e intervalli, una verità indipendente dalla
taratura, commit e istantanea dei dati, l'effetto sul carico di allerte, e una
decisione coerente con il gate. Ogni regola qui guarda se la prova c'è e dove;
non ricalcola nessun numero e non ne inventa: un valore ``null`` non è
riportato.

Le regole, le chiavi che cercano e quali sono bloccanti sono in
``config/lab_review.yaml``. Tutto qui è puro: raccogliere il materiale è di
:mod:`limen.cli.lab_review`. Il commento facoltativo dell'LLM entra con
:func:`with_critique` e non tocca né le voci né il verdetto.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import cache
from importlib import resources
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.command_names import canonical_command

#: Cambia se cambia la forma della revisione salvata.
SCHEMA = 1

Status = Literal["pass", "fail", "not_applicable"]
Verdict = Literal["ok", "warnings", "blocking_failures"]

RULE_IDS: tuple[str, ...] = (
    "base_rate",
    "split_declared",
    "sealed_period",
    "sample_and_intervals",
    "truth_independence",
    "provenance",
    "alert_load",
    "decision_consistency",
)

_DIRTY_SUFFIX = "+modifiche"
_TRUE = frozenset({"1", "true", "yes", "on"})
_FALSE = frozenset({"0", "false", "no", "off"})
#: Lo stesso margine del backtest frane quando confronta carico e tetto.
_LOAD_TOLERANCE = 1e-9


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RuleConfig(_Strict):
    title: str
    blocking: bool
    commands: list[str] | None = None
    keys: list[str] = Field(default_factory=list)
    hit_keys: list[str] = Field(default_factory=list)
    base_keys: list[str] = Field(default_factory=list)
    sample_keys: list[str] = Field(default_factory=list)
    interval_pairs: list[tuple[str, str]] = Field(default_factory=list)
    arguments: list[str] = Field(default_factory=list)
    parameter: str | None = None
    gate_keys: list[str] = Field(default_factory=list)
    per_comune: bool = False


class LlmConfig(_Strict):
    max_tokens: int = Field(gt=0)
    system: str = Field(min_length=1)


class Checklist(_Strict):
    version: int
    rules: dict[str, RuleConfig]
    llm: LlmConfig

    @model_validator(mode="after")
    def _all_rules(self) -> Self:
        missing = sorted(set(RULE_IDS) - set(self.rules))
        unknown = sorted(set(self.rules) - set(RULE_IDS))
        if missing or unknown:
            raise ValueError(f"regole mancanti {missing} o ignote {unknown}")
        from limen.core.lab import COMANDI

        for rid, r in self.rules.items():
            stray = sorted(set(r.commands or ()) - set(COMANDI))
            if stray:
                raise ValueError(f"{rid}: comandi non del laboratorio {stray}")
        return self


def read_checklist(text: str) -> Checklist:
    return Checklist.model_validate(yaml.safe_load(text))


def _checklist_text() -> str:
    return resources.files("limen.config").joinpath("lab_review.yaml").read_text("utf-8")


@cache
def checklist() -> Checklist:
    """La checklist versionata nel pacchetto."""
    return read_checklist(_checklist_text())


@cache
def checklist_sha256() -> str:
    return hashlib.sha256(_checklist_text().encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Exposure:
    """Una riga di ``lab_exposures`` della corsa (#873)."""

    attempt: int
    holdout_id: int | None
    final_attempt: bool
    starts_on: date | None
    ends_on: date | None


@dataclass(frozen=True, slots=True)
class Material:
    """Ciò che il revisore legge di un esperimento finito, e nient'altro."""

    experiment_id: int
    name: str
    command: str
    hazard: str | None
    state: str
    parameters: Mapping[str, str] = field(default_factory=dict)
    arguments: Sequence[str] = ()
    metrics: Mapping[str, Any] | None = None
    provenance: Mapping[str, Any] | None = None
    fingerprint: str | None = None
    fingerprint_inputs: Mapping[str, Any] | None = None
    #: L'ultimo tentativo: il suo numero, commit e impronta (#871).
    attempt: int | None = None
    attempt_commit: str | None = None
    attempt_fingerprint: str | None = None
    attempt_fingerprint_inputs: Mapping[str, Any] | None = None
    exposures: Sequence[Exposure] = ()
    decision: str | None = None


@dataclass(frozen=True, slots=True)
class Item:
    id: str
    title: str
    status: Status
    blocking: bool
    evidence: tuple[str, ...] = ()
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "blocking": self.blocking,
            "evidence": list(self.evidence),
            "note": self.note,
        }


# --- lettura delle metriche ---------------------------------------------------


def walk(obj: Any, prefix: str = "metriche") -> Iterator[tuple[str, str, Any]]:
    """``(percorso, chiave, valore)`` di ogni nodo, in profondità."""
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            path = f"{prefix}.{k}"
            yield path, str(k), v
            yield from walk(v, path)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, f"{prefix}[{i}]")


def _reported(value: Any) -> bool:
    """Un numero riportato: non nullo, non un booleano, non una lista vuota."""
    if value is None or isinstance(value, bool):
        return False
    if isinstance(value, int | float):
        return True
    return bool(value)


def _show(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.4g}"
    if isinstance(value, Mapping | list):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)[:80]
    return str(value)


def find(metrics: Mapping[str, Any] | None, keys: Sequence[str]) -> list[str]:
    """I puntatori ``percorso=valore`` delle chiavi riportate, nell'ordine."""
    wanted = set(keys)
    return [
        f"{path}={_show(v)}" for path, k, v in walk(metrics or {}) if k in wanted and _reported(v)
    ]


def _intervals(metrics: Mapping[str, Any] | None, pairs: Sequence[tuple[str, str]]) -> list[str]:
    out: list[str] = []
    nodes: list[tuple[str, Any]] = [("metriche", metrics or {})]
    nodes += [(p, v) for p, _, v in walk(metrics or {})]
    for path, node in nodes:
        if not isinstance(node, Mapping):
            continue
        for lo, hi in pairs:
            if _reported(node.get(lo)) and _reported(node.get(hi)):
                out.append(f"{path}=[{_show(node[lo])}, {_show(node[hi])}]")
    return out


def _applies(rule: RuleConfig, m: Material) -> bool:
    return rule.commands is None or canonical_command(m.command) in rule.commands


def _argument(arguments: Sequence[str], name: str) -> str | None:
    found: str | None = None
    for i, a in enumerate(arguments):
        if a == name and i + 1 < len(arguments):
            found = arguments[i + 1]
        elif a.startswith(name + "="):
            found = a.split("=", 1)[1]
    return found


# --- le regole ----------------------------------------------------------------

Outcome = tuple[Status, tuple[str, ...], str]


def rule_base_rate(m: Material, r: RuleConfig, _decision: str | None) -> Outcome:
    hits = find(m.metrics, r.hit_keys)
    if not hits:
        return "not_applicable", (), "nessun tasso di successo fra le metriche"
    bases = find(m.metrics, r.base_keys)
    if not bases:
        return "fail", tuple(hits), "tasso di successo senza tasso di base né quota di allerta"
    return "pass", (*hits, *bases), ""


def rule_split_declared(m: Material, r: RuleConfig, _decision: str | None) -> Outcome:
    if not _applies(r, m):
        return "not_applicable", (), f"{m.command} rigioca una configurazione fissa"
    evidence = find(m.metrics, r.keys)
    evidence += [f"argomenti {a}={v}" for a in r.arguments if (v := _argument(m.arguments, a))]
    if not evidence:
        return "fail", (), "nessuno split calibrazione/prova dichiarato"
    return "pass", tuple(evidence), ""


def rule_sealed_period(m: Material, _r: RuleConfig, _decision: str | None) -> Outcome:
    if not m.exposures:
        return "fail", (), "nessuna esposizione registrata (corsa di prima del registro #873?)"
    touched = [e for e in m.exposures if e.holdout_id is not None]
    final = [e for e in touched if e.final_attempt]
    if final:
        e = final[0]
        return (
            "fail",
            tuple(
                f"lab_exposures: tentativo {x.attempt}, holdout {x.holdout_id}, "
                f"{x.starts_on}..{x.ends_on}, final_attempt"
                for x in final
            ),
            f"tentativo finale sul periodo sigillato (holdout {e.holdout_id}): "
            "i numeri non servono a tarare",
        )
    evidence = tuple(
        f"lab_exposures: tentativo {e.attempt}, {e.starts_on}..{e.ends_on}, "
        + (f"holdout {e.holdout_id} letto senza tarare" if e.holdout_id else "fuori dal sigillo")
        for e in m.exposures
    )
    return "pass", evidence, ""


def rule_sample_and_intervals(m: Material, r: RuleConfig, _decision: str | None) -> Outcome:
    if not _applies(r, m):
        return "not_applicable", (), f"{m.command} non stima un tasso"
    samples = find(m.metrics, r.sample_keys)
    intervals = _intervals(m.metrics, r.interval_pairs)
    missing = [
        what for what, got in (("numerosità", samples), ("intervalli", intervals)) if not got
    ]
    if missing:
        return "fail", (*samples, *intervals), "mancano: " + ", ".join(missing)
    return "pass", (*samples, *intervals), ""


def rule_truth_independence(m: Material, r: RuleConfig, _decision: str | None) -> Outcome:
    if not _applies(r, m):
        return "not_applicable", (), f"{m.command} non legge la verità"
    if r.parameter and (value := m.parameters.get(r.parameter, "").strip().lower()):
        pointer = f"parametri.{r.parameter}={value}"
        if value in _TRUE:
            return "pass", (pointer,), ""
        if value in _FALSE:
            return "fail", (pointer,), "verità non filtrata per indipendenza"
    declared = [(p, v) for p, k, v in walk(m.metrics or {}) if k in r.keys and v is not None]
    if any(v is True for _, v in declared):
        return "pass", tuple(f"{p}=true" for p, v in declared if v is True), ""
    if declared:
        return "fail", tuple(f"{p}={_show(v)}" for p, v in declared), "verità non indipendente"
    return "fail", (), "indipendenza della verità non dichiarata (audit #874)"


def _fingerprint_doc(m: Material) -> tuple[str, Mapping[str, Any] | None]:
    if m.attempt_fingerprint_inputs is not None:
        return (
            f"esperimenti_tentativi[{m.attempt}].fingerprint_inputs",
            m.attempt_fingerprint_inputs,
        )
    return "esperimenti.fingerprint_inputs", m.fingerprint_inputs


def rule_provenance(m: Material, _r: RuleConfig, _decision: str | None) -> Outcome:
    evidence: list[str] = []
    missing: list[str] = []
    fp = m.attempt_fingerprint or m.fingerprint
    if fp:
        evidence.append(f"fingerprint={fp[:12]}")
    else:
        missing.append("impronta")
    where, doc = _fingerprint_doc(m)
    code = (doc or {}).get("code") or {}
    commit = m.attempt_commit or code.get("commit") or (m.provenance or {}).get("commit")
    if commit:
        evidence.append(f"commit={commit}")
    else:
        missing.append("commit")
    data = (doc or {}).get("data") or {}
    snapshot = [k for k in ("catalogue", "dataset_versions") if data.get(k) is not None]
    if snapshot:
        evidence.append(f"{where}.data: " + ", ".join(snapshot))
    else:
        missing.append("istantanea dei dati")
    if missing:
        return "fail", tuple(evidence), "mancano: " + ", ".join(missing)
    if str(commit).endswith(_DIRTY_SUFFIX):
        return "fail", tuple(evidence), "commit con modifiche non registrate: non si rifà"
    return "pass", tuple(evidence), ""


def rule_alert_load(m: Material, r: RuleConfig, _decision: str | None) -> Outcome:
    if not _applies(r, m):
        return "not_applicable", (), f"{m.command} non produce allerte"
    evidence = find(m.metrics, r.keys)
    if not evidence:
        return "fail", (), "effetto sul carico di allerte non riportato"
    return "pass", tuple(evidence), ""


GateReading = Literal["go", "no_go", "indeterminate"]


def _normalise_outcome(value: Any) -> GateReading:
    if value is True:
        return "go"
    if value is False:
        return "no_go"
    text = str(value).strip().upper().replace("-", "_")
    if text in {"GO", "PASS"}:
        return "go"
    if text in {"NO_GO", "FAIL"}:
        return "no_go"
    return "indeterminate"


def declared_gates(m: Material, r: RuleConfig) -> list[tuple[str, GateReading]]:
    """I gate che la misura dichiara, con il loro esito."""
    return gates_in(m.metrics, r)


_CHECK_OUTCOME: dict[GateReading, str] = {
    "go": "GO",
    "no_go": "NO-GO",
    "indeterminate": "inconclusive",
}


def check_outcome(value: Any) -> str | None:
    """L'esito di un controllo in una grafia sola: ``GO``, ``NO-GO``, ``inconclusive``.

    I report lo scrivono in grafie diverse (il canary GloFAS ``INCONCLUSIVE``,
    i controlli di produzione ``inconclusive``); ``None`` se non lo scrivono."""
    return None if value is None else _CHECK_OUTCOME[_normalise_outcome(value)]


def gate_readings(metrics: Mapping[str, Any] | None) -> set[GateReading]:
    """Gli esiti dei gate che le metriche dichiarano (regola ``decision_consistency``)."""
    return {g for _, g in gates_in(metrics, checklist().rules["decision_consistency"])}


def declares_gate(metrics: Mapping[str, Any] | None) -> bool:
    """Se le metriche dichiarano un gate.

    Una misura senza gate (un backtest d'osservazione, un report) non chiede
    un GO/NO-GO: il decisore AI la lascia stare."""
    return bool(gate_readings(metrics))


def gates_in(metrics: Mapping[str, Any] | None, r: RuleConfig) -> list[tuple[str, GateReading]]:
    """I gate dichiarati in ``metrics``, con il loro esito."""
    out: list[tuple[str, GateReading]] = []
    for path, key, value in walk(metrics or {}):
        segments = set(path.replace("[", ".").split("."))
        if key == "outcome" and segments & set(r.gate_keys):
            out.append((f"{path}={_show(value)}", _normalise_outcome(value)))
    pc = (metrics or {}).get("per_comune")
    if r.per_comune and isinstance(pc, Mapping):
        needed = ("eventi", "colti_carico", "carico_effettivo", "obiettivo", "carico_massimo")
        if all(_reported(pc.get(k)) for k in needed) and pc["eventi"] > 0:
            share = pc["colti_carico"] / pc["eventi"]
            ok = (
                share >= pc["obiettivo"]
                and pc["carico_effettivo"] <= pc["carico_massimo"] + _LOAD_TOLERANCE
            )
            out.append(
                (
                    f"metriche.per_comune: colti {pc['colti_carico']}/{pc['eventi']} "
                    f"(obiettivo {_show(pc['obiettivo'])}), carico "
                    f"{_show(pc['carico_effettivo'])} (tetto {_show(pc['carico_massimo'])})",
                    "go" if ok else "no_go",
                )
            )
    return out


def rule_decision_consistency(m: Material, r: RuleConfig, decision: str | None) -> Outcome:
    if decision is None:
        return "not_applicable", (), "nessuna decisione da confrontare"
    gates = declared_gates(m, r)
    evidence = tuple(p for p, _ in gates)
    readings = {g for _, g in gates}
    if decision == "INCONCLUSIVE":
        # Un gate che dice no è una violazione dimostrata, anche se un altro non
        # si può misurare: resta NO-GO.
        if "no_go" in readings:
            return "fail", evidence, "INCONCLUSIVE con un gate non superato: è un NO-GO"
        return "pass", evidence, ""
    if decision == "NO-GO":
        if readings == {"go"}:
            return "pass", evidence, "NO-GO con il gate superato: l'operatore è più severo"
        return "pass", evidence, ""
    if not gates:
        return "fail", (), "GO senza un gate dichiarato nelle metriche"
    if readings != {"go"}:
        return "fail", evidence, "GO con un gate non superato o indeterminato"
    return "pass", evidence, ""


RuleFn = Callable[[Material, RuleConfig, str | None], Outcome]

RULES: dict[str, RuleFn] = {
    "base_rate": rule_base_rate,
    "split_declared": rule_split_declared,
    "sealed_period": rule_sealed_period,
    "sample_and_intervals": rule_sample_and_intervals,
    "truth_independence": rule_truth_independence,
    "provenance": rule_provenance,
    "alert_load": rule_alert_load,
    "decision_consistency": rule_decision_consistency,
}


class NotReviewableError(ValueError):
    """Si rivede solo una misura finita."""


def verdict_of(items: Sequence[Item]) -> Verdict:
    if any(i.status == "fail" and i.blocking for i in items):
        return "blocking_failures"
    if any(i.status == "fail" for i in items):
        return "warnings"
    return "ok"


def review(
    m: Material,
    *,
    decision: str | None = None,
    now: datetime,
    cl: Checklist | None = None,
    cl_sha256: str | None = None,
) -> dict[str, Any]:
    """La revisione di una misura finita, come documento JSON.

    ``decision`` è quella proposta (``lab decide``); senza, quella già
    registrata sull'esperimento."""
    if m.state != "finito":
        raise NotReviewableError(f"esperimento {m.experiment_id} è {m.state}, non finito")
    cl = cl or checklist()
    decided = decision if decision is not None else m.decision
    items: list[Item] = []
    for rid in RULE_IDS:
        rule = cl.rules[rid]
        status, evidence, note = RULES[rid](m, rule, decided)
        items.append(Item(rid, rule.title, status, rule.blocking, evidence, note))
    verdict = verdict_of(items)
    return {
        "schema": SCHEMA,
        "checklist_version": cl.version,
        "checklist_sha256": cl_sha256 if cl_sha256 is not None else checklist_sha256(),
        "experiment": m.experiment_id,
        "name": m.name,
        "command": m.command,
        "hazard": m.hazard,
        "attempt": m.attempt,
        "fingerprint": m.attempt_fingerprint or m.fingerprint,
        "decision": decided,
        "reviewed_at": now.isoformat(timespec="seconds"),
        "verdict": verdict,
        "blocking_failures": [i.id for i in items if i.status == "fail" and i.blocking],
        "items": [i.as_dict() for i in items],
        "critique": None,
    }


def blocking_failures(doc: Mapping[str, Any] | None) -> list[str]:
    return list((doc or {}).get("blocking_failures") or [])


_MARK = {"pass": "PASS", "fail": "FAIL", "not_applicable": "n/a"}


def to_markdown(doc: Mapping[str, Any]) -> str:
    """La revisione da leggere, con le stesse voci del JSON."""
    lines = [
        f"# Revisione dell'esperimento {doc['experiment']} — {doc['name']}",
        "",
        f"- comando: `{doc['command']}`, pericolo: {doc['hazard'] or 'tutti'}, "
        f"tentativo: {doc['attempt']}",
        f"- impronta: `{(doc['fingerprint'] or 'nessuna')[:12]}`",
        f"- decisione: {doc['decision'] or 'nessuna'}",
        f"- checklist v{doc['checklist_version']} (`{doc['checklist_sha256'][:12]}`), "
        f"{doc['reviewed_at']}",
        f"- **verdetto: {doc['verdict']}**",
        "",
        "| voce | esito | bloccante | prove | nota |",
        "|---|---|---|---|---|",
    ]
    for i in doc["items"]:
        evidence = "<br>".join(f"`{e}`" for e in i["evidence"]) or "—"
        lines.append(
            f"| {i['title']} (`{i['id']}`) | {_MARK[i['status']]} | "
            f"{'sì' if i['blocking'] else 'no'} | {evidence} | {i['note'] or ''} |"
        )
    critique = doc.get("critique")
    if critique:
        lines += [
            "",
            f"## Commento ({critique['model']}, non vincolante)",
            "",
            critique["text"],
        ]
    return "\n".join(lines) + "\n"


def critique_payload(doc: Mapping[str, Any]) -> str:
    """Il solo JSON che l'LLM riceve: voci e prove, niente report né parametri."""
    return json.dumps(
        {
            "command": doc["command"],
            "hazard": doc["hazard"],
            "decision": doc["decision"],
            "items": doc["items"],
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def with_critique(doc: Mapping[str, Any], text: str, model: str | None) -> dict[str, Any]:
    """La revisione con il commento: voci, verdetto e bloccanti restano quelli."""
    return {**doc, "critique": {"model": model or "ignoto", "text": text.strip()}}


__all__ = [
    "RULES",
    "RULE_IDS",
    "SCHEMA",
    "Checklist",
    "Exposure",
    "Item",
    "Material",
    "NotReviewableError",
    "RuleConfig",
    "blocking_failures",
    "check_outcome",
    "checklist",
    "checklist_sha256",
    "critique_payload",
    "declared_gates",
    "declares_gate",
    "find",
    "gates_in",
    "read_checklist",
    "review",
    "to_markdown",
    "verdict_of",
    "walk",
    "with_critique",
]
