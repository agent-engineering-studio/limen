"""Il profilo solo locale (#878): con ``LLM__LOCAL_ONLY`` nessun ruolo arriva al cloud.

Il resolver sceglie il motore locale anche con le chiavi cloud nel .env e
rifiuta le configurazioni che arriverebbero comunque al cloud; il client del
gateway scarta una risposta servita da un modello a pagamento; i due lavori che
vanno solo a Claude non partono; ``llm-check --capabilities`` non sonda i modelli
a pagamento.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import respx
from limen_agents.llm import Capabilities, LocalOnlyError

from limen.agents.llm_factory import budget, llamacpp_factory
from limen.agents.llm_factory.base import ChatMessage, LlmFactoryError
from limen.agents.llm_factory.llamacpp_factory import LlamaCppChatClient, LlamaCppFactory
from limen.agents.llm_factory.ollama_factory import OllamaFactory
from limen.agents.llm_factory.resolver import resolve_llm_factory
from limen.api.jobs import fedelta_racconti, raccolta_eventi
from limen.cli import llm_check
from limen.config.settings import LLMSettings, Settings
from limen.data.repos import spesa_llm_repo
from limen.integrations._http import SharedHttpClient

_GATEWAY = "http://gateway.test:8091"
_MSG = [ChatMessage(role="user", content="ciao")]


async def _nessuna_spesa_openai(_modelli: object) -> Decimal:
    return Decimal(0)


def _settings(*, chiave: str | None = None, **llm: Any) -> Settings:
    return cast(
        Settings,
        cast(Any, Settings)(_env_file=None, llm=LLMSettings(**llm), anthropic_api_key=chiave),
    )


# --------------------------------------------------------------------------- resolver


def test_le_chiavi_cloud_non_spostano_il_profilo_locale() -> None:
    f = resolve_llm_factory(_settings(chiave="sk-ant", local_only=True))
    assert isinstance(f, LlamaCppFactory)


def test_senza_profilo_la_chiave_vince_come_prima() -> None:
    f = resolve_llm_factory(_settings(chiave="sk-ant"))
    assert f.provider == "anthropic"


def test_un_provider_cloud_esplicito_ferma_l_avvio() -> None:
    with pytest.raises(LlmFactoryError, match="LLM__LOCAL_ONLY=true"):
        resolve_llm_factory(_settings(chiave="sk-ant", local_only=True, provider="anthropic"))


def test_ollama_cloud_non_e_locale() -> None:
    with pytest.raises(LlmFactoryError, match="Ollama Cloud"):
        resolve_llm_factory(_settings(local_only=True, provider="ollama", ollama_api_key="k"))
    f = resolve_llm_factory(_settings(local_only=True, provider="ollama"))
    assert isinstance(f, OllamaFactory)


def test_un_nome_a_pagamento_del_gateway_ferma_l_avvio() -> None:
    with pytest.raises(LlmFactoryError, match="fast-cloud"):
        resolve_llm_factory(_settings(local_only=True, llamacpp_model="fast-cloud"))
    with pytest.raises(LlmFactoryError, match="quality-cloud"):
        resolve_llm_factory(_settings(local_only=True, models={"briefing": "quality-cloud"}))


def test_un_ruolo_locale_dichiarato_passa() -> None:
    f = resolve_llm_factory(_settings(local_only=True, models={"briefing": "chat"}))
    assert isinstance(f, LlamaCppFactory)
    assert f.create("Briefing").model == "chat"  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- gateway


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    righe: list[dict[str, Any]] = []

    async def _spesa() -> Decimal:
        return Decimal(0)

    async def _registra(**kw: Any) -> None:
        righe.append(kw)

    monkeypatch.setattr(budget, "_tetto", budget._nuovo_tetto())
    monkeypatch.setattr(llamacpp_factory, "_pagati_osservati", set())
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese", _spesa)
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese_dei_modelli", _nessuna_spesa_openai)
    monkeypatch.setattr(spesa_llm_repo, "registra", _registra)
    return righe


@pytest.fixture
async def gateway() -> AsyncIterator[None]:
    await SharedHttpClient.aclose()
    yield
    await SharedHttpClient.aclose()


def _risposta(effettivo: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "x",
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 200},
        },
        headers={"x-litellm-model-name": effettivo},
    )


def _client(monkeypatch: pytest.MonkeyPatch, *, local_only: bool) -> LlamaCppChatClient:
    s = _settings(local_only=local_only)
    monkeypatch.setattr(llamacpp_factory, "get_settings", lambda: s)
    return LlamaCppChatClient(base_url=_GATEWAY, model="chat", ruolo="Briefing")


@respx.mock
async def test_un_fallback_del_gateway_verso_claude_si_scarta_e_si_paga(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    # Il gateway riporta l'id del modello che ha generato, non l'alias.
    respx.post(f"{_GATEWAY}/v1/chat/completions").mock(
        return_value=_risposta("anthropic/claude-haiku-5-5")
    )
    client = _client(monkeypatch, local_only=True)
    with pytest.raises(LocalOnlyError, match="claude-haiku-5-5"):
        await client.chat(_MSG)
    # La spesa fatta resta nel conto del mese, con il suo costo: il tetto la vede.
    assert [r["modello"] for r in registro] == ["claude-haiku-5-5"]
    assert registro[0]["costo_usd"] > 0


@respx.mock
async def test_un_nome_visto_andare_a_claude_non_si_richiama(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    # Il profilo CPU del gateway con il profilo locale: `chat` è Claude.
    route = respx.post(f"{_GATEWAY}/v1/chat/completions").mock(
        return_value=_risposta("anthropic/claude-haiku-5-5")
    )
    client = _client(monkeypatch, local_only=True)
    for _ in range(2):
        with pytest.raises(LocalOnlyError):
            await client.chat(_MSG)
    assert route.call_count == 1


@respx.mock
async def test_anche_l_alias_a_pagamento_si_scarta(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    respx.post(f"{_GATEWAY}/v1/chat/completions").mock(return_value=_risposta("fast-cloud"))
    with pytest.raises(LocalOnlyError, match="fast-cloud"):
        await _client(monkeypatch, local_only=True).chat(_MSG)


@respx.mock
async def test_due_chiamate_concorrenti_non_si_scambiano_il_modello(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    # Prima la risposta locale: un nome già visto andare a Claude non si
    # richiamerebbe, e la seconda chiamata non arriverebbe al gateway.
    risposte = iter([_risposta("openai/chat-8b"), _risposta("anthropic/claude-haiku-5-5")])
    respx.post(f"{_GATEWAY}/v1/chat/completions").mock(side_effect=lambda _r: next(risposte))
    client = _client(monkeypatch, local_only=True)
    esiti = await asyncio.gather(client.chat(_MSG), client.chat(_MSG), return_exceptions=True)
    assert sorted(type(e).__name__ for e in esiti) == ["LocalOnlyError", "str"]


@respx.mock
async def test_una_risposta_locale_passa(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    respx.post(f"{_GATEWAY}/v1/chat/completions").mock(return_value=_risposta("openai/chat-8b"))
    assert await _client(monkeypatch, local_only=True).chat(_MSG) == "ok"


@respx.mock
async def test_senza_profilo_il_fallback_passa_come_prima(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], gateway: None
) -> None:
    respx.post(f"{_GATEWAY}/v1/chat/completions").mock(
        return_value=_risposta("anthropic/claude-haiku-5-5")
    )
    assert await _client(monkeypatch, local_only=False).chat(_MSG) == "ok"


# --------------------------------------------------------------------------- lavori solo Claude


async def test_il_revisore_di_fedelta_non_parte() -> None:
    s = _settings(chiave="sk-ant", local_only=True, models={"fedelta": "claude-sonnet-5-5"})
    out = await fedelta_racconti.controlla_fedelta(s)
    assert out["status"] == "skipped" and out["reason"] == "LLM__LOCAL_ONLY=true"


async def test_la_raccolta_eventi_non_parte() -> None:
    s = _settings(chiave="sk-ant", local_only=True, models={"eventi": "claude-sonnet-5-5"})
    out = await raccolta_eventi.raccogli(s)
    assert out["status"] == "skipped" and out["reason"] == "LLM__LOCAL_ONLY=true"


# ------------------------------------------------------------------------- llm-check --capabilities


async def _senza_db() -> AsyncIterator[None]:
    yield


async def test_capacita_sonda_i_modelli_locali_e_salta_quelli_a_pagamento(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    s = _settings(models={"briefing": "fast-cloud", "risk_analyst": "chat"})
    sondati: list[str] = []

    async def _probe(base_url: str, model: str, **_kw: Any) -> Capabilities:
        sondati.append(model)
        return Capabilities(model=model, json_valid=True, json_correct=True, tools_ok=False)

    _capacita(monkeypatch, s, _probe)
    assert await llm_check.run(capacita=True) == 0
    out = capsys.readouterr().out
    assert "fast-cloud" not in sondati and "chat" in sondati
    assert '"skipped": "a pagamento: non sondato"' in out
    assert '"tools_ok": false' in out


def _capacita(monkeypatch: pytest.MonkeyPatch, s: Settings, sonda: Any) -> None:
    async def _run() -> int:
        return 0

    monkeypatch.setattr(llm_check, "get_settings", lambda: s)
    monkeypatch.setattr(llamacpp_factory, "get_settings", lambda: s)
    monkeypatch.setattr(llm_check, "probe", sonda)
    monkeypatch.setattr(llm_check, "_run", _run)
    monkeypatch.setattr(llm_check, "lifespan_pool", asynccontextmanager(_senza_db))


async def test_capacita_scrive_la_spesa_e_segnala_il_cloud(
    monkeypatch: pytest.MonkeyPatch, registro: list[dict[str, Any]], capsys: Any
) -> None:
    s = _settings(models={"risk_analyst": "chat"})

    async def _probe(base_url: str, model: str, **_kw: Any) -> Capabilities:
        return Capabilities(
            model=model,
            effective_model="claude-haiku-5-5",
            json_valid=True,
            prompt_tokens=1000,
            completion_tokens=200,
        )

    _capacita(monkeypatch, s, _probe)
    assert await llm_check.run(capacita=True) == 1
    assert registro[0]["origine"] == "llm-check" and registro[0]["costo_usd"] > 0
    assert '"servito_dal_cloud": true' in capsys.readouterr().out


async def test_capacita_senza_motore_locale_esce_uno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s = _settings(chiave="sk-ant", provider="anthropic")

    async def _run() -> int:
        return 0

    monkeypatch.setattr(llm_check, "get_settings", lambda: s)
    monkeypatch.setattr(llm_check, "_run", _run)
    monkeypatch.setattr(llm_check, "lifespan_pool", asynccontextmanager(_senza_db))
    assert await llm_check.run(capacita=True) == 1


def test_capacita_e_un_opzione_del_comando() -> None:
    from limen.cli.main import _build_parser

    args = _build_parser().parse_args(["llm-check", "--capabilities"])
    assert args.capacita is True
    assert SimpleNamespace(**vars(_build_parser().parse_args(["llm-check"]))).capacita is False
