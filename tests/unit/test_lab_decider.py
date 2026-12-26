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
    assert "non cambia niente;" not in _CFG.llm.system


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
        '{"decision": "hold", "rationale_it": "x", "confidence": 0.9}',
    ],
)
def test_an_unreadable_verdict_is_refused(answer: str) -> None:
    with pytest.raises(ld.InvalidVerdictError):
        ld.parse_verdict(answer, "experiment", _CFG)


@pytest.mark.parametrize(
    ("kind", "positive", "expected"),
    [
        ("parameter_version", "activate", "hold"),
        ("planner_proposal", "accept", "hold"),
        ("experiment", "go", "inconclusive"),
    ],
)
def test_a_doubtful_positive_choice_is_not_terminal(
    kind: str, positive: str, expected: str
) -> None:
    low = _CFG.min_confidence / 2
    text = json.dumps({"decision": positive, "rationale_it": "forse", "confidence": low})
    v = ld.parse_verdict(text, kind, _CFG)
    assert (v.decision, v.downgraded) == (expected, True)


def test_memory_prefers_the_same_hazard_and_region_then_the_last_known_outcomes() -> None:
    subject = ld.Subject("experiment", 1, "x", hazard="landslide", region="it-liguria")
    same = _past(label="stessa", days_ago=30)
    other = _past(hazard="wildfire", region=None, label="altra", days_ago=2)
    pending_other = _past(hazard="flood", region=None, outcome="pending", label="attesa")
    chosen = ld.select_memory([other, pending_other, same], subject, _CFG)
    assert chosen[0].label == "stessa"
    assert "altra" in [p.label for p in chosen]
    assert "attesa" not in [p.label for p in chosen]


def test_the_prompt_carries_who_decided_the_gate_and_self_assessment() -> None:
    subject = ld.Subject("experiment", 1, "x", hazard="landslide")
    reverted = replace(
        _past(),
        outcome="reverted",
        outcome_note="rollback: carico 9 %",
        actor="lab-runner:gate",
        gate_passed=True,
        self_assessed=False,
    )
    mine = replace(_past(), actor="ai-decider:chat", self_assessed=True)
    system, user = ld.build_messages(subject, [reverted, mine], _CFG)
    past = json.loads(user)["past_decisions"]
    assert system == _CFG.llm.system
    assert (past[0]["actor"], past[0]["gate_passed"], past[0]["self_assessed"]) == (
        "lab-runner:gate",
        True,
        False,
    )
    assert past[0]["outcome_note"] == "rollback: carico 9 %"
    assert (past[1]["actor"], past[1]["self_assessed"]) == ("ai-decider:chat", True)


def _item(**kw: Any) -> ld.OutcomeInput:
    base: dict[str, Any] = {
        "kind": "parameter_version",
        "decision": "activate",
        "decided_at": _NOW - timedelta(days=3),
    }
    return ld.OutcomeInput(**{**base, **kw})


def _outcome(**kw: Any) -> tuple[str, bool] | None:
    found = ld.outcome_of(_item(**kw), now=_NOW, cfg=_CFG)
    return None if found is None else (found.outcome, found.self_assessed)


def test_parameter_outcomes() -> None:
    window = _CFG.outcomes.parameter_window_days
    assert _outcome(version_status="rolled_back") == ("reverted", False)
    assert _outcome(version_status="active") is None
    assert _outcome(version_status="active", decided_at=_NOW - timedelta(days=window)) == (
        "confirmed",
        False,
    )
    assert _outcome(version_status="retired") == ("confirmed", False)


_PROPOSAL = {"kind": "planner_proposal", "decision": "accept", "experiment_id": 9}


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        # GO: confermata; valutata da sé se il GO l'ha scelto il modello.
        ({"experiment_decision": "GO", "experiment_has_gate": True}, ("confirmed", False)),
        (
            {
                "experiment_decision": "GO",
                "experiment_has_gate": True,
                "experiment_decided_by_model": True,
            },
            ("confirmed", True),
        ),
        # NO-GO del gate dichiarato: una ragione scientifica.
        (
            {
                "experiment_decision": "NO-GO",
                "experiment_has_gate": True,
                "experiment_gate_failed": True,
            },
            ("reverted", False),
        ),
        # NO-GO per una voce d'infrastruttura (gate che dice GO): resta in attesa.
        ({"experiment_decision": "NO-GO", "experiment_has_gate": True}, None),
        # Corsa fallita o annullata: in attesa, `lab retry` può ancora chiuderla.
        ({"experiment_state": "fallito"}, None),
        ({"experiment_state": "annullato"}, None),
        # Misura senza gate finita: confermata, mai smentita per non averne uno.
        ({"experiment_state": "finito"}, ("confirmed", False)),
        ({"experiment_state": "finito", "experiment_has_gate": True}, None),
        ({"experiment_state": "in_corso"}, None),
    ],
)
def test_accepted_proposal_outcomes(run: dict[str, Any], expected: tuple[str, bool] | None) -> None:
    assert _outcome(**_PROPOSAL, **run) == expected


def test_experiment_decision_outcomes() -> None:
    days = _CFG.outcomes.experiment_window_days
    go = {"kind": "experiment", "decision": "go"}
    assert _outcome(**go, human_decision="NO-GO") == ("reverted", False)
    assert _outcome(**go) is None
    old = _NOW - timedelta(days=days)
    assert _outcome(**go, decided_at=old) == ("confirmed", True)


# --- il job -----------------------------------------------------------------


class _Client:
    model = "chat"

    def __init__(self, *answers: str | Exception) -> None:
        self.answers = list(answers)
        self.calls: list[list[Any]] = []

    async def chat(self, messages: list[Any], **_kw: Any) -> str:
        self.calls.append(messages)
        answer = self.answers[min(len(self.calls), len(self.answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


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


class _Log:
    """Il registro in memoria, con l'indice unico parziale della migrazione."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.held: set[tuple[str, int]] = set()
        self.spend: tuple[int, str] | None = None

    def visible(self) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["executed"] is True]

    async def record(self, d: ai_repo.NewDecision) -> int | None:
        if d.decision != "hold" and any(
            (r["d"].subject_kind, r["d"].subject_id, r["d"].decision)
            == (d.subject_kind, d.subject_id, d.decision)
            and r["executed"] is not False
            for r in self.rows
        ):
            return None
        self.rows.append({"d": d, "executed": d.executed})
        return len(self.rows)

    async def set_executed(self, rid: int, executed: bool) -> None:
        self.rows[rid - 1]["executed"] = executed


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> _Log:
    from limen.core import lab_control

    store = _Log()

    async def _none(*_a: Any, **_k: Any) -> Any:
        return None

    async def _empty(*_a: Any, **_k: Any) -> list[Any]:
        return []

    async def _zero(*_a: Any, **_k: Any) -> int:
        return 0

    async def _held(_h: int) -> set[tuple[str, int]]:
        return set(store.held)

    async def _spend(*_a: Any) -> tuple[int, str] | None:
        return store.spend

    async def _not_paused() -> bool:
        return False

    monkeypatch.setattr(ai_repo, "record", store.record)
    monkeypatch.setattr(ai_repo, "set_executed", store.set_executed)
    monkeypatch.setattr(ai_repo, "latest_spend", _spend)
    monkeypatch.setattr(ai_repo, "pending_outcomes", _empty)
    monkeypatch.setattr(ai_repo, "memory_pool", _empty)
    monkeypatch.setattr(ai_repo, "held_since", _held)
    monkeypatch.setattr(ai_repo, "reconcile_interrupted", _zero)
    monkeypatch.setattr(lab_control, "is_paused", _not_paused)
    return store


def _decisions(store: _Log) -> list[tuple[str, bool | None, str | None]]:
    return [(r["d"].decision, r["d"].gate_passed, r["d"].model) for r in store.visible()]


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

    state: dict[str, Any] = {"blocking": [], "decided": [], "ids": [7], "exp": _EXP, "ok": True}

    async def _pending(*_a: Any) -> list[int]:
        return list(state["ids"])

    async def _dettaglio(eid: int) -> Any:
        return replace(state["exp"], id=eid)

    async def _material(_id: int) -> Any:
        return object()

    def _review(_m: Any, *, decision: str, now: datetime) -> dict[str, Any]:
        assert decision == "GO"
        items = [
            {"id": b, "status": "fail", "blocking": True, "note": "manca", "evidence": []}
            for b in state["blocking"]
        ]
        return {"items": items, "blocking_failures": list(state["blocking"])}

    async def _decidi(
        eid: int, decisione: str, nota: str, *, force: bool, actor: str, only_if_undecided: bool
    ) -> Esito:
        assert only_if_undecided
        state["decided"].append((eid, decisione, force, actor))
        return Esito(0, "Decisione registrata.") if state["ok"] else Esito(1, "Già deciso.")

    monkeypatch.setattr(ai_repo, "pending_experiments", _pending)
    monkeypatch.setattr(esperimenti_repo, "dettaglio", _dettaglio)
    monkeypatch.setattr(esperimenti_repo, "review_material", _material)
    monkeypatch.setattr(lab_review, "review", _review)
    monkeypatch.setattr(lab_azioni, "decidi", _decidi)
    return state


async def test_a_failed_gate_is_a_no_go_without_calling_the_model(
    log: _Log, experiment: dict[str, Any]
) -> None:
    experiment["exp"] = replace(_EXP, metriche={"gate": {"outcome": "NO-GO"}})
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert client.calls == []
    assert experiment["decided"] == [(7, "NO-GO", True, ld.GATE_ACTOR)]
    assert _decisions(log) == [("no_go", False, None)]


@pytest.mark.parametrize(
    "metriche",
    [
        # Il gate non sa: evidenza insufficiente (#978).
        {"gate": {"outcome": "inconclusive"}},
        {"gate": {"outcome": "INCONCLUSIVE"}},
        # Il gate dice GO, ma una voce d'infrastruttura blocca (provenienza).
        {"gate": {"outcome": "GO"}},
    ],
)
async def test_missing_evidence_is_inconclusive_never_a_no_go(
    log: _Log, experiment: dict[str, Any], metriche: dict[str, Any]
) -> None:
    experiment["exp"] = replace(_EXP, metriche=metriche)
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    # Nessun modello: un suggerimento AI non può farne un GO.
    assert client.calls == []
    assert experiment["decided"] == [(7, "INCONCLUSIVE", True, ld.GATE_ACTOR)]
    assert _decisions(log) == [("inconclusive", False, None)]


async def test_one_proven_failure_stays_no_go_even_if_another_gate_is_unknown(
    log: _Log, experiment: dict[str, Any]
) -> None:
    experiment["exp"] = replace(
        _EXP,
        metriche={"gate": {"outcome": "inconclusive"}, "gate_on_test": {"outcome": "NO-GO"}},
    )
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert experiment["decided"] == [(7, "NO-GO", True, ld.GATE_ACTOR)]


async def test_a_measure_without_a_declared_gate_is_left_alone(
    log: _Log, experiment: dict[str, Any]
) -> None:
    experiment["exp"] = replace(_EXP, comando="backtest-flood", metriche={"hit_rate": 0.7})
    experiment["blocking"] = ["decision_consistency"]
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert client.calls == [] and experiment["decided"] == [] and log.rows == []


async def test_a_passed_gate_asks_the_model_and_records_who_answered(
    log: _Log, experiment: dict[str, Any]
) -> None:
    log.spend = (41, "quality-cloud")
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert len(client.calls) == 1
    assert experiment["decided"] == [(7, "GO", False, "ai-decider:quality-cloud")]
    [row] = log.visible()
    assert (row["d"].decision, row["d"].model, row["d"].llm_spend_id) == ("go", "quality-cloud", 41)
    assert row["d"].actor == "ai-decider:quality-cloud"


async def test_a_human_decision_mid_round_is_never_overwritten(
    log: _Log, experiment: dict[str, Any]
) -> None:
    # Deciso da una persona dopo l'elenco: il decisore lo rilegge e non scrive niente.
    experiment["exp"] = replace(_EXP, decisione="NO-GO", decisione_at=_NOW)
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert client.calls == [] and experiment["decided"] == [] and log.rows == []


async def test_a_human_decision_that_wins_the_race_leaves_no_visible_row(
    log: _Log, experiment: dict[str, Any]
) -> None:
    # La persona arriva fra la rilettura e la scrittura: il guard non tocca la riga.
    experiment["ok"] = False
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.experiments()
    assert log.visible() == [] and d.report.decided == []
    assert [r["executed"] for r in log.rows] == [False]


async def test_the_budget_cap_stops_later_subjects_and_steps(
    monkeypatch: pytest.MonkeyPatch, log: _Log, experiment: dict[str, Any]
) -> None:
    experiment["ids"] = [7, 8]
    client = _Client(BudgetExceededError("tetto"))
    later: list[str] = []

    async def _proposals(self: Any) -> None:
        later.append("proposals")

    monkeypatch.setattr(decider.Decider, "proposals", _proposals)
    report = await decider.Decider(_deps(client), _CFG).run_steps(("experiments", "proposals"))
    assert report.budget_reached
    assert len(client.calls) == 1
    assert later == [] and experiment["decided"] == [] and log.rows == []


async def test_an_invalid_verdict_leaves_the_subject_pending(
    log: _Log, experiment: dict[str, Any]
) -> None:
    client = _Client('{"decision": "forse", "rationale_it": "x", "confidence": 0.9}')
    await decider.Decider(_deps(client), _CFG).experiments()
    assert len(client.calls) == 1 and experiment["decided"] == [] and log.rows == []


async def test_at_most_max_llm_calls_per_run(log: _Log, experiment: dict[str, Any]) -> None:
    cap = _CFG.max_llm_calls_per_run
    experiment["ids"] = list(range(1, cap + 3))
    client = _Client(_answer("go"))
    d = decider.Decider(_deps(client), _CFG)
    await d.experiments()
    assert len(client.calls) == cap
    assert len(log.visible()) == cap
    assert len(d.report.skipped) == 2


async def test_the_same_subject_is_recorded_once(log: _Log, experiment: dict[str, Any]) -> None:
    experiment["blocking"] = ["provenance"]
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.experiments()
    await d.experiments()
    assert len(log.visible()) == 1 and len(d.report.decided) == 1


async def test_past_outcomes_reach_the_prompt(
    monkeypatch: pytest.MonkeyPatch, log: _Log, experiment: dict[str, Any]
) -> None:
    reverted = replace(_past(), outcome="reverted", outcome_note="esperimento 3: NO-GO")

    async def _pool(_n: int) -> list[ld.PastDecision]:
        return [reverted]

    monkeypatch.setattr(ai_repo, "memory_pool", _pool)
    client = _Client(_answer("no_go"))
    await decider.Decider(_deps(client), _CFG).run_steps(("experiments",))
    user = json.loads(client.calls[0][1].content)
    assert user["past_decisions"][0]["outcome_note"] == "esperimento 3: NO-GO"
    assert _decisions(log) == [("no_go", True, "chat")]


async def test_one_failing_subject_does_not_stop_the_round(
    monkeypatch: pytest.MonkeyPatch, log: _Log, experiment: dict[str, Any]
) -> None:
    experiment["ids"] = [6, 7]
    real = esperimenti_repo.dettaglio

    async def _dettaglio(eid: int) -> Any:
        if eid == 6:
            raise RuntimeError("db")
        return await real(eid)

    monkeypatch.setattr(esperimenti_repo, "dettaglio", _dettaglio)
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.run_steps(("experiments",))
    assert d.report.failed == ["experiment:6"]
    assert [e[0] for e in experiment["decided"]] == [7]


async def test_the_pause_is_checked_before_each_subject(
    monkeypatch: pytest.MonkeyPatch, log: _Log, experiment: dict[str, Any]
) -> None:
    from limen.core import lab_control

    experiment["ids"] = [7, 8]
    calls = {"n": 0}

    async def _paused_after_first() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    monkeypatch.setattr(lab_control, "is_paused", _paused_after_first)
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    report = await d.run_steps(("experiments",))
    assert report.paused
    assert [e[0] for e in experiment["decided"]] == [7]


# --- proposte del planner ---------------------------------------------------


@pytest.fixture
def proposal(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.cli import lab_proposte
    from limen.data.repos import lab_proposte_repo

    state: dict[str, Any] = {"recheck": [], "accepted": [], "rejected": [], "today": (0, 0)}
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

    async def _oggi(*, baseline: bool = False) -> tuple[int, int]:
        today: tuple[int, int] = state["today"]
        return today

    monkeypatch.setattr(lab_proposte_repo, "lista", _lista)
    monkeypatch.setattr(lab_proposte_repo, "rifiuta", _rifiuta)
    monkeypatch.setattr(lab_proposte_repo, "oggi", _oggi)
    monkeypatch.setattr(lab_proposte, "recheck", _recheck)
    monkeypatch.setattr(lab_proposte, "accept", _accept)
    return state


async def test_a_proposal_that_fails_the_recheck_is_rejected_without_the_model(
    log: _Log, proposal: dict[str, Any]
) -> None:
    proposal["recheck"] = ["la finestra tocca il periodo sigillato"]
    client = _Client(_answer("accept"))
    await decider.Decider(_deps(client), _CFG).proposals()
    assert client.calls == []
    assert proposal["rejected"][0][1] == ld.GATE_ACTOR
    assert _decisions(log) == [("reject", False, None)]


async def test_an_accepted_proposal_goes_through_the_operator_function(
    log: _Log, proposal: dict[str, Any]
) -> None:
    client = _Client(_answer("accept"))
    await decider.Decider(_deps(client), _CFG).proposals()
    assert proposal["accepted"] == [(4, "ai-decider:chat")]
    [row] = log.visible()
    assert (row["d"].decision, row["d"].gate_passed, row["d"].region) == (
        "accept",
        None,
        "it-liguria",
    )
    # Il giudice non sa chi ha proposto: il confronto #870 resta cieco.
    assert "proposed_by" not in json.loads(client.calls[0][1].content)["subject"]["evidence"]


async def test_the_daily_cap_is_shared_with_the_planner(
    log: _Log, proposal: dict[str, Any]
) -> None:
    from limen.core import lab_broker

    proposal["today"] = (0, lab_broker.policy().max_enqueued_per_day)
    client = _Client(_answer("accept"))
    d = decider.Decider(_deps(client), _CFG)
    await d.proposals()
    assert client.calls == [] and proposal["accepted"] == [] and log.rows == []
    assert "tetto giornaliero" in d.report.skipped[0]


async def test_a_doubtful_accept_holds_cools_down_and_can_be_accepted_later(
    log: _Log, proposal: dict[str, Any]
) -> None:
    client = _Client(_answer("accept", confidence=0.1), _answer("accept"))
    await decider.Decider(_deps(client), _CFG).proposals()
    assert proposal["accepted"] == [] and proposal["rejected"] == []
    assert _decisions(log) == [("hold", None, "chat")]

    # Nel raffreddamento non si richiede al modello.
    log.held = {("planner_proposal", 4)}
    await decider.Decider(_deps(client), _CFG).run_steps(("proposals",))
    assert len(client.calls) == 1

    # Dopo il raffreddamento, un accept vale anche dopo un hold.
    log.held = set()
    await decider.Decider(_deps(client), _CFG).run_steps(("proposals",))
    assert proposal["accepted"] == [(4, "ai-decider:chat")]
    assert [r[0] for r in _decisions(log)] == ["hold", "accept"]


# --- versioni di parametri --------------------------------------------------


@pytest.fixture
def version(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.cli import lab_azioni, lab_params
    from limen.data.repos import lab_parameters_repo

    state: dict[str, Any] = {
        "action": "activate",
        "approved": [],
        "audit": [],
        "status": "proposed",
    }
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

    async def _by_id(_id: int) -> Any:
        return replace(v, status=state["status"])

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
    monkeypatch.setattr(lab_parameters_repo, "by_id", _by_id)
    monkeypatch.setattr(lab_parameters_repo, "record", _record)
    monkeypatch.setattr(lab_params, "latest_evidence", _evidence)
    monkeypatch.setattr(lab_params, "evaluate", _evaluate)
    monkeypatch.setattr(lab_azioni, "params_approve", _approve)
    return state


async def test_a_policy_reject_needs_no_model(log: _Log, version: dict[str, Any]) -> None:
    version["action"] = "reject"
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert client.calls == []
    assert version["audit"] == [("reject", ld.GATE_ACTOR)]
    assert _decisions(log) == [("reject", False, None)]


async def test_policy_hold_waits_and_activate_goes_through_approve(
    log: _Log, version: dict[str, Any]
) -> None:
    version["action"] = "hold"
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert client.calls == [] and log.rows == []

    version["action"] = "activate"
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert version["approved"] == [(11, "ai-decider:chat")]
    assert _decisions(log) == [("activate", True, "chat")]


async def test_a_database_rejection_closes_the_decision_as_a_gate_reject(
    monkeypatch: pytest.MonkeyPatch, log: _Log, version: dict[str, Any]
) -> None:
    from limen.cli import lab_azioni, lab_params

    async def _closed(vid: int, note: str, actor: str) -> Esito:
        version["approved"].append((vid, actor))
        version["status"] = "rejected"
        return Esito(
            lab_params.DB_REJECTED,
            error="Non attivata: proposta 11 chiusa dal database: window_days 9 fuori da [1, 5]",
        )

    monkeypatch.setattr(lab_azioni, "params_approve", _closed)
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client), _CFG).parameter_versions()

    assert version["approved"] == [(11, "ai-decider:chat")]
    # L'attivazione non avvenuta resta non eseguita; lo stato è il rifiuto del database.
    assert [(r["d"].decision, r["executed"]) for r in log.rows] == [
        ("activate", False),
        ("reject", True),
    ]
    assert _decisions(log) == [("reject", False, None)]
    reject = log.rows[1]["d"]
    assert reject.actor == ld.GATE_ACTOR
    assert "window_days 9 fuori da [1, 5]" in reject.rationale_it
    assert reject.evidence is not None and reject.evidence["requested"] == "activate"
    assert "window_days 9" in reject.evidence["db_rejection"]

    # La proposta chiusa non torna nel giro dopo: nessun nuovo tentativo.
    async def _none_proposed(_h: str, _k: str) -> list[Any]:
        return []

    from limen.data.repos import lab_parameters_repo

    monkeypatch.setattr(lab_parameters_repo, "proposed", _none_proposed)
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert len(client.calls) == 1 and len(log.rows) == 2


async def test_a_refusal_that_leaves_the_version_open_records_no_reject(
    monkeypatch: pytest.MonkeyPatch, log: _Log, version: dict[str, Any]
) -> None:
    from limen.cli import lab_azioni

    async def _refused(vid: int, note: str, actor: str) -> Esito:
        return Esito(1, error="Non attivata: la versione attiva è cambiata")

    monkeypatch.setattr(lab_azioni, "params_approve", _refused)
    await decider.Decider(_deps(_Client(_answer("activate"))), _CFG).parameter_versions()
    assert [(r["d"].decision, r["executed"]) for r in log.rows] == [("activate", False)]
    assert _decisions(log) == []


async def test_a_doubtful_activation_is_a_hold_not_a_reject(
    log: _Log, version: dict[str, Any]
) -> None:
    client = _Client(_answer("activate", confidence=0.1))
    await decider.Decider(_deps(client), _CFG).parameter_versions()
    assert version["approved"] == [] and version["audit"] == []
    assert _decisions(log) == [("hold", True, "chat")]


async def test_a_version_the_runner_decided_meanwhile_is_left_alone(
    log: _Log, version: dict[str, Any]
) -> None:
    version["status"] = "active"
    for answer in ("activate", "reject"):
        await decider.Decider(_deps(_Client(_answer(answer))), _CFG).parameter_versions()
    assert version["approved"] == [] and version["audit"] == [] and log.rows == []


async def test_without_the_apply_switch_no_version_is_touched(
    log: _Log, version: dict[str, Any]
) -> None:
    client = _Client(_answer("activate"))
    await decider.Decider(_deps(client, apply=False), _CFG).parameter_versions()
    assert client.calls == [] and version["approved"] == [] and log.rows == []


# --- esiti e job ------------------------------------------------------------


async def test_outcomes_are_closed_from_the_subject_state(
    monkeypatch: pytest.MonkeyPatch, log: _Log
) -> None:
    closed: list[tuple[int, str, bool]] = []

    async def _pending() -> list[ai_repo.PendingOutcome]:
        return [
            ai_repo.PendingOutcome(1, _item(version_status="rolled_back")),
            # `outcomes()` legge l'ora vera: con `_NOW` fisso la finestra prima o poi scade.
            ai_repo.PendingOutcome(
                2,
                _item(version_status="active", decided_at=datetime.now(UTC) - timedelta(days=3)),
            ),
            ai_repo.PendingOutcome(
                3,
                _item(
                    kind="experiment",
                    decision="go",
                    decided_at=_NOW - timedelta(days=_CFG.outcomes.experiment_window_days + 1),
                ),
            ),
        ]

    async def _set(did: int, outcome: str, note: str, self_assessed: bool) -> bool:
        closed.append((did, outcome, self_assessed))
        return True

    monkeypatch.setattr(ai_repo, "pending_outcomes", _pending)
    monkeypatch.setattr(ai_repo, "set_outcome", _set)
    d = decider.Decider(_deps(_Client(_answer("go"))), _CFG)
    await d.outcomes()
    assert closed == [(1, "reverted", False), (3, "confirmed", True)]
    assert d.report.outcomes == {"reverted": 1, "confirmed": 1}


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


async def test_a_doubtful_go_is_inconclusive_not_a_no_go(
    log: _Log, experiment: dict[str, Any]
) -> None:
    client = _Client(_answer("go", confidence=0.1))
    await decider.Decider(_deps(client), _CFG).experiments()
    assert experiment["decided"][0][1] == "INCONCLUSIVE"
    assert _decisions(log)[0][0] == "inconclusive"


# --- gli obiettivi nel contesto (#345, decisione del 10/12/2026) -------------


async def test_the_prompt_carries_the_objectives_and_the_run_effect(
    log: _Log, experiment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from limen.core import lab_objectives as lo

    metrics = {
        "gate": {"outcome": "GO"},
        "anticipated": {"share_gated": 0.82},
        "load": {"plus24": {"share_gated": 0.095}},
    }
    experiment["exp"] = replace(
        _EXP,
        comando="production-check",
        parametri={"LIMEN_PRODUCTION_CHECK_HAZARD": "landslide"},
        metriche=metrics,
    )
    official = lo.Run(
        1,
        "landslide",
        "production-check",
        {"LIMEN_PRODUCTION_CHECK_HAZARD": "landslide"},
        [],
        {"anticipated": {"share_gated": 0.74}, "load": {"plus24": {"share_gated": 0.097}}},
        _NOW - timedelta(days=7),
    )

    async def _load(_today: Any) -> tuple[list[lo.ObjectiveProgress], list[lo.Run]]:
        return lo.progress([official], _NOW.date()), [official]

    monkeypatch.setattr(lo, "load_progress", _load)
    client = _Client(_answer("go"))
    d = decider.Decider(_deps(client), _CFG)
    await d._load_objectives()
    await d.experiments()
    payload = json.loads(client.calls[0][1].content)
    by_id = {o["objective"]: o for o in payload["objectives"]}
    assert set(by_id) == {"landslide_712", "limen90_landslide"}
    effect = {e["metric"]: e for e in by_id["landslide_712"]["run_effect"]}
    assert effect["recall_72h"]["run_value"] == 0.82
    assert effect["recall_72h"]["official_gap"] == pytest.approx(0.06)
    assert effect["recall_72h"]["run_gap"] == 0.0
    # Il contesto non cambia il gate: decide il modello, dopo il gate.
    assert experiment["decided"] == [(7, "GO", False, "ai-decider:chat")]


async def test_objectives_unavailable_leave_an_empty_context(
    log: _Log, experiment: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from limen.core import lab_objectives as lo

    async def _broken(_today: Any) -> Any:
        raise RuntimeError("database giù")

    monkeypatch.setattr(lo, "load_progress", _broken)
    client = _Client(_answer("go"))
    await decider.Decider(_deps(client), _CFG).run_steps(("experiments",))
    payload = json.loads(client.calls[0][1].content)
    assert payload["objectives"] == []
