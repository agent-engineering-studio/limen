"""Il decisore AI del laboratorio: gate prima del modello, memoria, esiti (migrazione 131)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from limen_agents.llm.budget import BudgetExceededError

from limen.config.settings import Settings
from limen.core import lab_decider as ld
from limen.core import parameter_promotion as pp
from limen.core.lab_control import Esito
from limen.data.repos import esperimenti_repo
from limen.data.repos import lab_ai_decisions_repo as ai_repo
from limen.lab_agents import decider

_NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
_CFG = ld.config()


def _past(
    kind: str = "experiment",
    *,
    hazard: str | None = "landslide",
    region: str | None = "it-liguria",
    outcome: str = "confirmed",
    days_ago: int = 1,
    label: str = "x",
) -> ld.PastDecision:
    return ld.PastDecision(
        kind=kind,
        label=label,
        hazard=hazard,
        region=region,
        decision="go",
        rationale_it="perché sì",
        outcome=outcome,
        outcome_note=None,
        decided_at=_NOW - timedelta(days=days_ago),
    )


# --- parte pura -------------------------------------------------------------


def test_the_config_loads() -> None:
    assert _CFG.max_llm_calls_per_run >= 1
    assert _CFG.outcomes.parameter_window_days > pp.policy().rollback.min_days


def test_a_verdict_is_read_from_the_json_answer() -> None:
    text = 'Ecco: {"decision": "GO", "rationale_it": "Recall 0,9 a carico 2 %.", "confidence": 0.8}'
    v = ld.parse_verdict(text, "experiment", _CFG)
    assert (v.decision, v.confidence, v.downgraded) == ("go", 0.8, False)


@pytest.mark.parametrize(
    "answer",
    [
        "niente",
        '{"decision": "activate", "rationale_it": "x", "confidence": 0.9}',
        '{"decision": "go", "rationale_it": "", "confidence": 0.9}',
        '{"decision": "go", "rationale_it": "x", "confidence": 2}',
    ],
)
def test_an_unreadable_verdict_is_refused(answer: str) -> None:
    with pytest.raises(ld.InvalidVerdictError):
        ld.parse_verdict(answer, "experiment", _CFG)


def test_a_doubtful_positive_choice_becomes_the_prudent_one() -> None:
    low = _CFG.min_confidence / 2
    text = json.dumps({"decision": "activate", "rationale_it": "forse", "confidence": low})
    v = ld.parse_verdict(text, "parameter_version", _CFG)
    assert v.decision == "reject"
    assert v.downgraded


def test_memory_prefers_the_same_hazard_and_region_then_the_last_known_outcomes() -> None:
    subject = ld.Subject("experiment", 1, "x", hazard="landslide", region="it-liguria")
    same = _past(label="stessa", days_ago=30)
    other = _past(hazard="wildfire", region=None, label="altra", days_ago=2)
    pending_other = _past(hazard="flood", region=None, outcome="pending", label="attesa")
    chosen = ld.select_memory([other, pending_other, same], subject, _CFG)
    assert chosen[0].label == "stessa"
    assert "altra" in [p.label for p in chosen]
    assert "attesa" not in [p.label for p in chosen]


def test_the_prompt_carries_past_decisions_with_their_outcome() -> None:
    subject = ld.Subject("experiment", 1, "x", hazard="landslide")
    reverted = replace(_past(), outcome="reverted", outcome_note="rollback: carico 9 %")
    system, user = ld.build_messages(subject, [reverted], _CFG)
    payload = json.loads(user)
    assert system == _CFG.llm.system
    assert payload["choices"] == ["go", "no_go"]
    assert payload["past_decisions"][0]["outcome"] == "reverted"
    assert payload["past_decisions"][0]["outcome_note"] == "rollback: carico 9 %"


def _item(**kw: Any) -> ld.OutcomeInput:
    base: dict[str, Any] = {
        "kind": "parameter_version",
        "decision": "activate",
        "decided_at": _NOW - timedelta(days=3),
    }
    return ld.OutcomeInput(**{**base, **kw})


def test_outcome_transitions() -> None:
    window = _CFG.outcomes.parameter_window_days
    rb = ld.outcome_of(
        _item(version_status="rolled_back", rollback_reasons=["carico"]), now=_NOW, cfg=_CFG
    )
    assert rb == ("reverted", "rollback: carico")
    assert ld.outcome_of(_item(version_status="active"), now=_NOW, cfg=_CFG) is None
    old = _item(version_status="active", decided_at=_NOW - timedelta(days=window))
    assert ld.outcome_of(old, now=_NOW, cfg=_CFG) == (
        "confirmed",
        f"attiva da {window} giorni senza rollback",
    )
    assert ld.outcome_of(_item(version_status="retired"), now=_NOW, cfg=_CFG) is not None
    proposal = {"kind": "planner_proposal", "decision": "accept", "experiment_id": 9}
    assert ld.outcome_of(_item(**proposal, experiment_decision="GO"), now=_NOW, cfg=_CFG) == (
        "confirmed",
        "esperimento 9: GO",
    )
    assert ld.outcome_of(_item(**proposal, experiment_decision="NO-GO"), now=_NOW, cfg=_CFG) == (
        "reverted",
        "esperimento 9: NO-GO",
    )
    # Una corsa con un gate ancora senza GO/NO-GO aspetta.
    gated = {**proposal, "experiment_state": "finito", "experiment_has_gate": True}
    assert ld.outcome_of(_item(**gated), now=_NOW, cfg=_CFG) is None
    assert ld.outcome_of(_item(**proposal), now=_NOW, cfg=_CFG) is None


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("finito", "confirmed"),
        ("fallito", "reverted"),
        ("annullato", "reverted"),
        ("in_corso", None),
    ],
)
def test_an_accepted_proposal_on_a_gateless_measure_follows_its_run(
    state: str, expected: str | None
) -> None:
    """Una misura senza gate non chiede GO/NO-GO: mai «reverted» per non averne uno."""
    item = _item(
        kind="planner_proposal",
        decision="accept",
        experiment_id=5,
        experiment_state=state,
        experiment_has_gate=False,
    )
    found = ld.outcome_of(item, now=_NOW, cfg=_CFG)
    assert (found[0] if found else None) == expected


# --- il job -----------------------------------------------------------------


class _Client:
    model = "chat"

    def __init__(self, answer: str | Exception) -> None:
        self.answer = answer
        self.calls: list[list[Any]] = []

    async def chat(self, messages: list[Any], **_kw: Any) -> str:
        self.calls.append(messages)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class _Factory:
    def __init__(self, client: _Client) -> None:
        self.client = client

    def create(self, role: str) -> _Client:
        assert role == decider.ROLE
        return self.client


def _deps(client: _Client, *, apply: bool = True) -> Any:
    settings = Settings.model_validate({"lab": {"apply": apply, "planner_allowed": True}})
    return SimpleNamespace(settings=settings, llm_factory=_Factory(client))


def _answer(decision: str, confidence: float = 0.9) -> str:
    return json.dumps({"decision": decision, "rationale_it": "Motivo.", "confidence": confidence})


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[ai_repo.NewDecision]:
    """Un registro in memoria con il vincolo unico della migrazione."""
    rows: list[ai_repo.NewDecision] = []

    async def _record(d: ai_repo.NewDecision) -> int | None:
        if any(
            (r.subject_kind, r.subject_id, r.decision) == (d.subject_kind, d.subject_id, d.decision)
            for r in rows
        ):
            return None
        rows.append(d)
        return len(rows)

    async def _none(*_a: Any, **_k: Any) -> Any:
        return None

    async def _empty(*_a: Any, **_k: Any) -> list[Any]:
        return []

    monkeypatch.setattr(ai_repo, "record", _record)
    monkeypatch.setattr(ai_repo, "latest_spend_id", _none)
    monkeypatch.setattr(ai_repo, "pending_outcomes", _empty)
    monkeypatch.setattr(ai_repo, "memory_pool", _empty)
    return rows


_EXP = esperimenti_repo.Esperimento(
    id=7,
    nome="benchmark Liguria",
    descrizione="",
    hazard_type="landslide",
    comando="benchmark",
    parametri={},
    argomenti=[],
    issue=None,
    stato="finito",
    priorita=0,
    creato_at=_NOW,
    iniziato_at=_NOW,
    finito_at=_NOW,
    avanzamento=None,
    metriche={"gate": {"outcome": "GO"}, "recall": 0.9},
    provenienza=None,
    errore=None,
    decisione=None,
    decisione_nota=None,
    decisione_at=None,
)


@pytest.fixture
def experiment(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.cli import lab_azioni
    from limen.core import lab_review

    state: dict[str, Any] = {"blocking": [], "decided": []}

    async def _pending(*_a: Any) -> list[int]:
        return [7]

    async def _dettaglio(_id: int) -> Any:
        return _EXP

    async def _material(_id: int) -> Any:
        return object()

    def _review(_m: Any, *, decision: str, now: datetime) -> dict[str, Any]:
        assert decision == "GO"
        items = [
            {"id": b, "status": "fail", "blocking": True, "note": "manca", "evidence": []}
            for b in state["blocking"]
        ]
        return {"items": items, "blocking_failures": list(state["blocking"])}

    async def _decidi(eid: int, decisione: str, nota: str, *, force: bool, actor: str) -> Esito:
        state["decided"].append((eid, decisione, force, actor))
        return Esito(0, "Decisione registrata.")

    monkeypatch.setattr(ai_repo, "pending_experiments", _pending)
    monkeypatch.setattr(esperimenti_repo, "dettaglio", _dettaglio)
    monkeypatch.setattr(esperimenti_repo, "review_material", _material)
    monkeypatch.setattr(lab_review, "review", _review)
    monkeypatch.setattr(lab_azioni, "decidi", _decidi)
    return state


async def test_a_failed_gate_is_a_no_go_without_calling_the_model(
    recorded: list[ai_repo.NewDecision], experiment: dict[str, Any]
) -> None:
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    d = decider.Decider(_deps(client), _CFG)
    await d.experiments()
    assert client.calls == []
    assert experiment["decided"] == [(7, "NO-GO", True, ld.GATE_ACTOR)]
    assert [(r.decision, r.gate_passed, r.model) for r in recorded] == [("no_go", False, None)]


async def test_a_measure_without_a_declared_gate_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
    recorded: list[ai_repo.NewDecision],
    experiment: dict[str, Any],
) -> None:
    gateless = replace(_EXP, comando="backtest-flood", metriche={"hit_rate": 0.7})

    async def _dettaglio(_id: int) -> Any:
        return gateless

    monkeypatch.setattr(esperimenti_repo, "dettaglio", _dettaglio)
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert client.calls == [] and experiment["decided"] == [] and recorded == []


async def test_a_passed_gate_asks_the_model_and_acts_as_ai_decider(
    recorded: list[ai_repo.NewDecision], experiment: dict[str, Any]
) -> None:
    client = _Client(_answer("go"))
    d = decider.Decider(_deps(client), _CFG)
    await d.experiments()
    assert len(client.calls) == 1
    assert experiment["decided"] == [(7, "GO", False, "ai-decider:chat")]
    row = recorded[0]
    assert (row.decision, row.gate_passed, row.model, row.actor) == (
        "go",
        True,
        "chat",
        "ai-decider:chat",
    )


async def test_the_budget_cap_stops_the_round_without_decisions(
    recorded: list[ai_repo.NewDecision], experiment: dict[str, Any]
) -> None:
    client = _Client(BudgetExceededError("tetto"))
    report = await decider.Decider(_deps(client), _CFG).run_steps(("experiments",))
    assert report.budget_reached
    assert experiment["decided"] == []
    assert recorded == []


async def test_the_same_subject_is_recorded_once(
    recorded: list[ai_repo.NewDecision], experiment: dict[str, Any]
) -> None:
    experiment["blocking"] = ["provenance"]
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.experiments()
    await d.experiments()
    assert len(recorded) == 1
    assert len(d.report.decided) == 1


async def test_past_outcomes_reach_the_prompt(
    monkeypatch: pytest.MonkeyPatch,
    recorded: list[ai_repo.NewDecision],
    experiment: dict[str, Any],
) -> None:
    reverted = replace(_past(), outcome="reverted", outcome_note="esperimento 3: NO-GO")

    async def _pool(_n: int) -> list[ld.PastDecision]:
        return [reverted]

    monkeypatch.setattr(ai_repo, "memory_pool", _pool)
    client = _Client(_answer("no_go"))
    await decider.Decider(_deps(client), _CFG).run_steps(("experiments",))
    user = json.loads(client.calls[0][1].content)
    assert user["past_decisions"][0]["outcome_note"] == "esperimento 3: NO-GO"
    assert recorded[0].decision == "no_go"


async def test_a_model_failure_leaves_the_subject_pending(
    recorded: list[ai_repo.NewDecision], experiment: dict[str, Any]
) -> None:
    await decider.Decider(_deps(_Client(RuntimeError("giù"))), _CFG).experiments()
    assert experiment["decided"] == []
    assert recorded == []


# --- proposte del planner ---------------------------------------------------


@pytest.fixture
def proposal(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.cli import lab_proposte
    from limen.data.repos import lab_proposte_repo

    state: dict[str, Any] = {"recheck": [], "accepted": [], "rejected": []}
    p = lab_proposte_repo.Proposta(
        id=4,
        hazard="landslide",
        comando="backtest",
        parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
        identita="i",
        nome="backtest Liguria 2024",
        ipotesi={"id": "h1", "statement": "s"},
        prove=("e1",),
        spazio_sha256="s",
        modello="chat",
        stato="proposta",
        motivi=[],
        esperimento_id=None,
        deciso_da=None,
        deciso_at=None,
        creata_at=_NOW,
    )

    async def _lista(_n: int = 100) -> list[Any]:
        return [p]

    async def _recheck(_p: Any, _day: Any) -> list[str]:
        return list(state["recheck"])

    async def _accept(pid: int, *, da: str, today: Any = None) -> tuple[int | None, str]:
        state["accepted"].append((pid, da))
        return 99, "In coda"

    async def _rifiuta(pid: int, *, da: str, motivo: str) -> bool:
        state["rejected"].append((pid, da, motivo))
        return True

    async def _zero() -> int:
        return 0

    monkeypatch.setattr(lab_proposte_repo, "lista", _lista)
    monkeypatch.setattr(lab_proposte_repo, "rifiuta", _rifiuta)
    monkeypatch.setattr(lab_proposte, "recheck", _recheck)
    monkeypatch.setattr(lab_proposte, "accept", _accept)
    monkeypatch.setattr(ai_repo, "accepted_today", _zero)
    return state


async def test_a_proposal_that_fails_the_recheck_is_rejected_without_the_model(
    recorded: list[ai_repo.NewDecision], proposal: dict[str, Any]
) -> None:
    proposal["recheck"] = ["la finestra tocca il periodo sigillato"]
    client = _Client(_answer("accept"))
    await decider.Decider(_deps(client), _CFG).proposals()
    assert client.calls == []
    assert proposal["rejected"][0][1] == ld.GATE_ACTOR
    assert (recorded[0].decision, recorded[0].gate_passed) == ("reject", False)


async def test_an_accepted_proposal_goes_through_the_operator_function(
    recorded: list[ai_repo.NewDecision], proposal: dict[str, Any]
) -> None:
    await decider.Decider(_deps(_Client(_answer("accept"))), _CFG).proposals()
    assert proposal["accepted"] == [(4, "ai-decider:chat")]
    row = recorded[0]
    assert (row.decision, row.gate_passed, row.region) == ("accept", None, "it-liguria")
    assert row.evidence is not None and row.evidence["experiment_id"] == 99


# --- versioni di parametri --------------------------------------------------


@pytest.fixture
def version(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.cli import lab_azioni, lab_params
    from limen.data.repos import lab_parameters_repo

    state: dict[str, Any] = {"action": "activate", "approved": [], "audit": []}
    v = lab_parameters_repo.ParameterVersion(
        id=11,
        hazard="landslide",
        kind="alert_rule",
        params={"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.4},
        params_sha256="s",
        status="proposed",
        source_experiment_id=3,
        gate={"outcome": "GO"},
        previous_id=None,
        created_at=_NOW,
        activated_at=None,
        ended_at=None,
    )

    async def _proposed(hazard: str, _kind: str) -> list[Any]:
        return [v] if hazard == "landslide" else []

    async def _evidence(_v: Any) -> None:
        return None

    async def _evaluate(_v: Any, **_k: Any) -> tuple[pp.Decision, None]:
        reasons = ("gate",) if state["action"] == "reject" else ()
        return pp.Decision(state["action"], reasons, False, {"gate": True}), None

    async def _approve(vid: int, note: str, actor: str) -> Esito:
        state["approved"].append((vid, actor))
        return Esito(0, "Attivata.")

    async def _record(_v: Any, decision: pp.Decision, *, actor: str) -> None:
        state["audit"].append((decision.action, actor))

    monkeypatch.setattr(lab_parameters_repo, "proposed", _proposed)
    monkeypatch.setattr(lab_parameters_repo, "record", _record)
    monkeypatch.setattr(lab_params, "latest_evidence", _evidence)
    monkeypatch.setattr(lab_params, "evaluate", _evaluate)
    monkeypatch.setattr(lab_azioni, "params_approve", _approve)
    return state


async def test_a_policy_reject_needs_no_model(
    recorded: list[ai_repo.NewDecision], version: dict[str, Any]
) -> None:
    version["action"] = "reject"
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert client.calls == []
    assert version["audit"] == [("reject", ld.GATE_ACTOR)]
    assert (recorded[0].decision, recorded[0].gate_passed) == ("reject", False)


async def test_hold_waits_and_activate_goes_through_approve(
    recorded: list[ai_repo.NewDecision], version: dict[str, Any]
) -> None:
    version["action"] = "hold"
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert client.calls == [] and recorded == []

    version["action"] = "activate"
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert version["approved"] == [(11, "ai-decider:chat")]
    assert (recorded[0].decision, recorded[0].gate_passed) == ("activate", True)


async def test_without_the_apply_switch_no_version_is_touched(
    recorded: list[ai_repo.NewDecision], version: dict[str, Any]
) -> None:
    client = _Client(_answer("activate"))
    d = decider.Decider(_deps(client, apply=False), _CFG)
    await d.parameter_versions()
    assert client.calls == [] and version["approved"] == [] and recorded == []


# --- esiti e job ------------------------------------------------------------


async def test_outcomes_are_closed_from_the_subject_state(
    monkeypatch: pytest.MonkeyPatch, recorded: list[ai_repo.NewDecision]
) -> None:
    closed: list[tuple[int, str, str]] = []

    async def _pending() -> list[ai_repo.PendingOutcome]:
        return [
            ai_repo.PendingOutcome(1, _item(version_status="rolled_back")),
            ai_repo.PendingOutcome(2, _item(version_status="active")),
        ]

    async def _set(did: int, outcome: str, note: str) -> bool:
        closed.append((did, outcome, note))
        return True

    monkeypatch.setattr(ai_repo, "pending_outcomes", _pending)
    monkeypatch.setattr(ai_repo, "set_outcome", _set)
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.outcomes()
    assert [(i, o) for i, o, _ in closed] == [(1, "reverted")]
    assert d.report.outcomes == {"reverted": 1}


async def test_the_job_skips_when_paused_or_not_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.core import lab_control

    async def _paused() -> bool:
        return True

    monkeypatch.setattr(lab_control, "is_paused", _paused)
    out = await decider.run_lab_decider(_deps(_Client(_answer("go"))))
    assert out["status"] == "skipped"
    deps = _deps(_Client(_answer("go")))
    deps.settings.lab.planner_allowed = False
    assert (await decider.run_lab_decider(deps))["reason"] == "LAB__PLANNER_ALLOWED=false"
