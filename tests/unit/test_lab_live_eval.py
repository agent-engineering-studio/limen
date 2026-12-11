"""La verifica settimanale degli agenti (limen-agents#24) nel servizio `lab-agents`."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from limen_agents.llm.capabilities import Capabilities
from limen_agents.llm.stub import StubChatClient

from limen.agents.llm_factory import budget
from limen.config.settings import Settings
from limen.lab_agents import live_eval


@dataclass
class _Factory:
    provider: str = "llamacpp"
    client: Any = field(default_factory=lambda: StubChatClient(default="not json"))
    roles: list[str] = field(default_factory=list)

    def create(self, agent_role: str) -> Any:
        self.roles.append(agent_role)
        return self.client


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    from limen.core import lab_control

    async def _no() -> bool:
        return False

    righe: list[dict[str, Any]] = []

    async def _registra(**kw: Any) -> None:
        righe.append(kw)

    monkeypatch.setattr(lab_control, "is_paused", _no)
    monkeypatch.setattr(budget, "registra", _registra)
    return righe


def _deps(factory: _Factory) -> Any:
    return SimpleNamespace(settings=Settings(), llm_factory=factory)


def _sonda(cap: Capabilities) -> Any:
    async def _probe(*_a: Any, **_k: Any) -> Capabilities:
        return cap

    return _probe


async def test_gateway_down_runs_no_suite_and_decides_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    giu = Capabilities(model="qwen", errors=("json: ConnectError",))
    monkeypatch.setattr(live_eval, "probe", _sonda(giu))
    factory = _Factory()
    out = await live_eval._measure(_deps(factory))
    assert factory.roles == [live_eval.ROLE]
    assert factory.client.calls == []
    assert out["verdict"] == "inconclusive"
    assert {g["gate"]: g["verdict"] for g in out["gates"]} == {
        "G2": "inconclusive",
        "G3": "inconclusive",
        "G4": "inconclusive",
    }


async def test_local_model_measured_and_probe_spend_recorded(
    monkeypatch: pytest.MonkeyPatch, _ambiente: list[dict[str, Any]]
) -> None:
    ok = Capabilities(
        model="qwen",
        effective_model="qwen",
        json_valid=True,
        json_correct=True,
        tools_ok=False,
        prompt_tokens=10,
        completion_tokens=5,
    )
    monkeypatch.setattr(live_eval, "probe", _sonda(ok))

    async def _mai(_m: str) -> None:
        raise AssertionError("un modello locale non passa dal tetto")

    monkeypatch.setattr(budget, "verifica", _mai)
    factory = _Factory()
    out = await live_eval._measure(_deps(factory))
    # Un modello che non risponde mai JSON è una misura: NO-GO, non inconcludente.
    assert out["verdict"] == "NO-GO"
    assert factory.client.calls
    assert _ambiente == [
        {
            "origine": "limen-live-eval",
            "modello": "qwen",
            "input_tokens": 10,
            "output_tokens": 5,
        }
    ]


@dataclass
class _Claude:
    """Claude come lo dà la fabbrica: il tetto prima di ogni chiamata."""

    model: str = "claude-haiku-5-5"
    answers: int = 0
    over_cap_after: int | None = None

    async def chat(self, messages: Any, **_: Any) -> str:
        if self.over_cap_after is not None and self.answers >= self.over_cap_after:
            raise budget.BudgetSuperatoError("tetto")
        self.answers += 1
        return "non json"


async def test_on_claude_a_pilot_runs_without_probe_and_without_g4(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _ok(_m: str) -> None:
        return None

    async def _mai(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("niente sonda: non c'è un gateway")

    monkeypatch.setattr(budget, "verifica", _ok)
    monkeypatch.setattr(live_eval, "probe", _mai)
    client = _Claude()
    out = await live_eval._measure(_deps(_Factory(provider="anthropic", client=client)))
    assert out["cases_per_suite"] == Settings().lab.live_eval_cases_per_suite
    assert {g["gate"] for g in out["gates"]} == {"G2", "G3"}
    assert out["verdict"] == "NO-GO"
    # Un pilota: pochi casi per suite, non le cinquanta della suite intera.
    assert 0 < client.answers <= 4 * 2 * Settings().lab.live_eval_cases_per_suite


async def test_the_cap_reached_mid_run_leaves_no_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _ok(_m: str) -> None:
        return None

    monkeypatch.setattr(budget, "verifica", _ok)
    client = _Claude(over_cap_after=1)
    out = await live_eval._measure(_deps(_Factory(provider="anthropic", client=client)))
    assert out["budget_exceeded"] is True
    assert out["verdict"] is None
    assert all(g["verdict"] is None for g in out["gates"])
    assert client.answers == 1


async def test_a_paid_model_at_the_cap_does_not_run(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _superato(_m: str) -> None:
        raise budget.BudgetSuperatoError("tetto")

    async def _mai(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("niente sonda a tetto pieno")

    monkeypatch.setattr(budget, "verifica", _superato)
    monkeypatch.setattr(live_eval, "probe", _mai)
    client = _Claude()
    out = await live_eval._measure(_deps(_Factory(provider="anthropic", client=client)))
    assert out["status"] == "skipped"
    assert out["verdict"] is None
    assert client.answers == 0


async def test_the_lab_pause_stops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.core import lab_control

    async def _si() -> bool:
        return True

    monkeypatch.setattr(lab_control, "is_paused", _si)
    out = await live_eval._measure(_deps(_Factory()))
    assert out["status"] == "skipped"
