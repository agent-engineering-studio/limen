"""OpenAI come alternativa a Claude: modelli per ruolo, listino, tetto proprio."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import ChatMessage, LlmFactoryError
from limen.agents.llm_factory.openai_factory import OpenAIChatClient, OpenAIFactory
from limen.agents.llm_factory.resolver import openai_role_models, resolve_llm_factory
from limen.config.settings import LLMProvider, LLMSettings, Settings
from limen.data.repos import spesa_llm_repo

_MSG = [ChatMessage(role="user", content="ciao")]


class Spesa:
    """``spesa_llm`` in memoria, divisa per modello."""

    def __init__(self) -> None:
        self.righe: list[dict[str, Any]] = []
        self.claude = Decimal(0)
        self.openai = Decimal(0)

    async def spesa_del_mese(self) -> Decimal:
        return self.claude + self.openai

    async def dei_modelli(self, _modelli: object) -> Decimal:
        return self.openai

    async def registra(self, **kw: Any) -> None:
        self.righe.append(kw)


@pytest.fixture
def spesa(monkeypatch: pytest.MonkeyPatch) -> Spesa:
    s = Spesa()
    monkeypatch.setattr(budget, "_tetto", budget._nuovo_tetto("anthropic"))
    monkeypatch.setattr(budget, "_tetto_openai", budget._nuovo_tetto("openai"))
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese", s.spesa_del_mese)
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese_dei_modelli", s.dei_modelli)
    monkeypatch.setattr(spesa_llm_repo, "registra", s.registra)
    return s


class _Sdk:
    """``chat.completions`` finto: registra le richieste, risponde ``testo``."""

    def __init__(self, testo: str = "risposta", motivo: str = "stop") -> None:
        self.richieste: list[dict[str, Any]] = []
        self._testo = testo
        self._motivo = motivo
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs: Any) -> Any:
        self.richieste.append(kwargs)
        messaggio = SimpleNamespace(content=self._testo, tool_calls=None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=messaggio, finish_reason=self._motivo)],
            usage=SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=100_000),
        )


def _client(modello: str, sdk: _Sdk) -> OpenAIChatClient:
    client = OpenAIChatClient(SecretStr("sk-test"), modello, ruolo="Briefing")
    assert client._completamenti is not None
    client._completamenti._sdk = sdk
    return client


def test_listino_openai_standard_e_batch() -> None:
    llm = LLMSettings()
    assert llm.fornitore("gpt-6-luna") == "openai"
    assert llm.fornitore("openai/gpt-6.2-sol") == "openai"
    assert llm.fornitore("claude-haiku-5-5") == "anthropic"
    assert llm.fornitore("chat") is None
    # 1M in + 1M out a listino: 0,10 + 0,50 $; il batch ne paga la metà.
    assert llm.costo_usd("gpt-6-luna", 1_000_000, 1_000_000) == Decimal("0.60")
    assert llm.costo_usd("gpt-6.2-sol", 1_000_000, 1_000_000, batch=True) == Decimal("6")
    assert llm.costo_usd("gpt-6.3-astra", 1_000_000, 0) == Decimal("8")


async def test_una_chiamata_openai_scrive_la_sua_riga_col_costo(spesa: Spesa) -> None:
    sdk = _Sdk()
    testo = await _client("gpt-6-luna", sdk).chat(_MSG, max_tokens=1000)
    assert testo == "risposta"
    [riga] = spesa.righe
    assert riga["origine"] == "Briefing" and riga["modello"] == "gpt-6-luna"
    # 1M in a 0,10 $ + 100k out a 0,50 $/M.
    assert riga["costo_usd"] == Decimal("0.15")


async def test_la_richiesta_e_adattata_ai_modelli_che_ragionano(spesa: Spesa) -> None:
    sdk = _Sdk()
    await _client("gpt-6-luna", sdk).chat(_MSG, temperature=0.0, max_tokens=1000)
    [richiesta] = sdk.richieste
    assert "temperature" not in richiesta and "max_tokens" not in richiesta
    assert richiesta["max_completion_tokens"] >= 25_000
    assert richiesta["reasoning_effort"] == "low"


async def test_un_modello_senza_prezzo_non_parte(spesa: Spesa) -> None:
    sdk = _Sdk()
    with pytest.raises(budget.BudgetSuperatoError, match="senza prezzo"):
        await _client("gpt-7-nova", sdk).chat(_MSG)
    assert sdk.richieste == [] and spesa.righe == []


async def test_il_tetto_openai_ferma_openai_e_non_claude(spesa: Spesa) -> None:
    spesa.openai = Decimal("10")
    sdk = _Sdk()
    with pytest.raises(budget.BudgetSuperatoError, match="tetto mensile OpenAI di 10 \\$"):
        await _client("gpt-6-luna", sdk).chat(_MSG)
    assert sdk.richieste == []
    # Claude legge solo la sua parte: 10 $ spesi su OpenAI non lo fermano.
    await budget.verifica("claude-haiku-5-5")


async def test_il_tetto_di_claude_non_ferma_openai(spesa: Spesa) -> None:
    spesa.claude = Decimal("10")
    with pytest.raises(budget.BudgetSuperatoError, match="tetto mensile di 10 \\$"):
        await budget.verifica("claude-haiku-5-5")
    await budget.verifica("gpt-6-luna")


async def test_senza_database_openai_non_parte(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _rotto(_modelli: object) -> Decimal:
        raise RuntimeError("DB pool not initialized")

    monkeypatch.setattr(budget, "_tetto_openai", budget._nuovo_tetto("openai"))
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese_dei_modelli", _rotto)
    with pytest.raises(budget.BudgetSuperatoError, match="non leggibile"):
        await budget.verifica_openai("gpt-6-luna")


async def test_una_risposta_vuota_o_tagliata_e_un_guasto_ma_si_paga(spesa: Spesa) -> None:
    with pytest.raises(LlmFactoryError, match="finish_reason=length"):
        await _client("gpt-6-luna", _Sdk(testo="", motivo="length")).chat(_MSG)
    assert len(spesa.righe) == 1


def _settings(**models: str) -> Settings:
    return Settings(
        openai_api_key=SecretStr("sk-test"),
        llm=LLMSettings(provider=LLMProvider.OPENAI, models=models),
    )


def test_i_ruoli_su_openai_seguono_i_livelli_di_claude() -> None:
    ruoli = openai_role_models(_settings())
    for haiku in ("Briefing", "RiskAnalyst", "Summarizer", "LiveEval"):
        assert ruoli[haiku] == "gpt-6-luna", haiku
    for sonnet in ("Planner", "Decider", "Extractor"):
        assert ruoli[sonnet] == "gpt-6.2-sol", sonnet


def test_un_id_openai_dichiarato_vince_un_id_claude_o_del_gateway_no() -> None:
    ruoli = openai_role_models(
        _settings(briefing="gpt-6.1-terra", planner="claude-sonnet-5-5", decider="chat")
    )
    assert ruoli["Briefing"] == "gpt-6.1-terra"
    assert ruoli["Planner"] == "gpt-6.2-sol"
    assert ruoli["Decider"] == "gpt-6.2-sol"


def test_il_resolver_con_openai_da_modelli_openai_e_il_suo_tetto() -> None:
    factory = resolve_llm_factory(_settings(briefing="claude-haiku-5-5"))
    assert isinstance(factory, OpenAIFactory)
    client = factory.create("Briefing")
    assert isinstance(client, OpenAIChatClient)
    assert client.model == "gpt-6-luna" and client.ruolo == "Briefing"
    assert client.budget is budget.BUDGET_OPENAI
    planner = factory.create("Planner")
    assert isinstance(planner, OpenAIChatClient) and planner.model == "gpt-6.2-sol"


def test_ogni_modello_predefinito_per_openai_ha_un_prezzo() -> None:
    llm = LLMSettings()
    for campo, modello in llm.openai_role_models.items():
        assert llm.fornitore(modello) == "openai", campo
