"""Pick the concrete :class:`LlmClientFactory` for the current process.

Precedence (identical in dev and prod, mirrors :mod:`limen.core.llm_resolver`):

1. Explicit ``LLM__PROVIDER`` override.
2. ``ANTHROPIC_API_KEY`` → Anthropic.
3. ``OPENAI_API_KEY`` → OpenAI.
4. Foundry credentials (Anthropic-on-Foundry or Azure-OpenAI-on-Foundry).
5. Otherwise → llama.cpp (the self-hosted inference server).

A cloud key always wins over the local engine unless ``LLM__PROVIDER`` is set
explicitly — so Claude is available but opt-in, selected by the mere presence
of ``ANTHROPIC_API_KEY``.

The fallback used to be Ollama. Deployments that relied on it implicitly must
now set ``LLM__PROVIDER=ollama``.

``LLM__LOCAL_ONLY=true`` (#878) replaces the precedence: never a cloud, keys or
not. An explicit cloud provider, an Ollama Cloud key or a role on a paid
gateway name is a :class:`LlmFactoryError`.

The resolver only **constructs** factories whose credentials/SDKs are
satisfied. That keeps the test path (Stub/Ollama) free of third-party
SDK imports.

The decision is limen-agents' own (:func:`limen_agents.llm.resolver.choose`,
through ``resolve`` with ``builders``): Limen gives it the credentials it has,
and builds every provider with its own factories (``SecretStr`` keys, the
``timeout_seconds`` of each role, its transport). It also logs the decisions
with its own fields, and rewords a missing credential with the environment
variables an operator sets.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import cast

from limen_agents.llm.resolver import (
    Builder,
    LlmConfig,
    LocalOnlyError,
    MissingCredentialsError,
    Provider,
    resolve,
    sdk_available,
)
from pydantic import SecretStr

from limen.agents.llm_factory.anthropic_factory import AnthropicFactory
from limen.agents.llm_factory.base import LlmClientFactory, LlmFactoryError
from limen.agents.llm_factory.foundry_factory import FoundryFactory
from limen.agents.llm_factory.llamacpp_factory import LlamaCppFactory
from limen.agents.llm_factory.ollama_factory import OllamaFactory
from limen.agents.llm_factory.openai_factory import OpenAIFactory
from limen.config.settings import LLMProvider, Settings, get_settings
from limen.core.logging import get_logger

log = get_logger(__name__)


# Agent-role label (what the workflow passes to ``factory.create``) → the
# ``LLMModels`` field that configures it, i.e. the LLM__MODELS__* env var.
_ROLE_FIELDS: dict[str, str] = {
    "RiskAnalyst": "risk_analyst",
    "Briefing": "briefing",
    "Orchestrator": "orchestrator",
    "Scorer": "scorer",
    "Summarizer": "summarizer",
    # Il planner del laboratorio (#870): propone misure, non tocca i punteggi.
    "Planner": "planner",
    # Il decisore AI del laboratorio (131): decide dentro i gate, non tocca i punteggi.
    "Decider": "decider",
    # L'estrattore degli eventi dalla stampa in chat: scrive candidati, non tocca i punteggi.
    "Extractor": "extractor",
    # La verifica settimanale degli agenti (limen-agents#24): misura, non decide.
    "LiveEval": "live_eval",
}


# The roles a factory can be asked for, in declaration order. Public so the
# `limen llm-check` command can probe every one without reaching into
# ``_ROLE_FIELDS``; :func:`role_models` is public for the same reason.
AGENT_ROLES: tuple[str, ...] = tuple(_ROLE_FIELDS)


def role_models(settings: Settings) -> dict[str, str]:
    """Map agent-role label → concrete model id from the LLMModels block."""
    m = settings.llm.models
    return {role: str(getattr(m, field)) for role, field in _ROLE_FIELDS.items()}


def _declared_role_models(settings: Settings) -> dict[str, str]:
    """The per-role map restricted to roles actually set in the environment.

    A per-role map *is* meaningful to the local engines now. Behind the LiteLLM
    gateway a model name is an arbitrary key in its ``model_list`` — ``fast``,
    ``chat``, ``extract`` — so this map is exactly how you stop one 4B model
    from having to serve both the Italian briefing and the JSON extraction.
    That was not true when the map could only hold Claude ids, which is why
    both local factories used to discard it.

    What is still true is that the :class:`LLMModels` *defaults* are Claude
    ids, and asking the gateway for ``claude-haiku-4-5`` is a 400, not a
    graceful fallback. Hence the filter: honour the roles the operator
    declared, and let every other role fall through to ``default_model``. A
    deployment that sets no LLM__MODELS__* keeps today's single-model
    behaviour; one that sets them gets real per-role routing.

    Do not go back to passing ``{}`` here — that silently discards the
    LLM__MODELS__* variables the compose file now sets.
    """
    declared = settings.llm.models.model_fields_set
    return {
        role: model
        for role, model in role_models(settings).items()
        if _ROLE_FIELDS[role] in declared and model.strip()
    }


def _build_anthropic(settings: Settings) -> AnthropicFactory:
    assert settings.anthropic_api_key is not None
    return AnthropicFactory(
        api_key=settings.anthropic_api_key,
        role_models=role_models(settings),
    )


#: Un id OpenAI (``gpt-6-luna``, ``o4-mini``), non un id Claude né un nome del gateway.
_ID_OPENAI = re.compile(r"^(gpt-|o\d|chatgpt-)")


def openai_role_models(settings: Settings) -> dict[str, str]:
    """Il modello OpenAI di ogni ruolo: il ``LLM__MODELS__*`` dichiarato, se è un id
    OpenAI, altrimenti ``LLM__OPENAI_ROLE_MODELS`` (Haiku → ``gpt-6-luna``,
    Sonnet → ``gpt-6.2-sol``).

    Le variabili per ruolo del compose e del ``.env`` portano nomi del gateway
    (``chat``) o id Claude: passati a OpenAI sarebbero un 404 a ogni chiamata.
    Un id OpenAI dichiarato vince anche se non ha prezzo: è il tetto a
    rifiutarlo, e il log dice perché.
    """
    llm = settings.llm
    dichiarati = _declared_role_models(settings)
    out: dict[str, str] = {}
    for role, field in _ROLE_FIELDS.items():
        modello = dichiarati.get(role, "").strip()
        if _ID_OPENAI.match(modello):
            out[role] = modello
        elif field in llm.openai_role_models:
            out[role] = llm.openai_role_models[field]
    return out


def _build_openai(settings: Settings) -> OpenAIFactory:
    assert settings.openai_api_key is not None
    return OpenAIFactory(
        api_key=settings.openai_api_key,
        role_models=openai_role_models(settings),
    )


def _build_foundry(settings: Settings) -> FoundryFactory:
    return FoundryFactory(
        role_models=role_models(settings),
        azure_endpoint=settings.azure_ai_endpoint,
        azure_api_key=settings.azure_ai_api_key,
        anthropic_endpoint=settings.anthropic_foundry_endpoint or settings.foundry_endpoint,
        anthropic_api_key=settings.anthropic_foundry_api_key or settings.foundry_api_key,
    )


def _build_ollama(settings: Settings) -> OllamaFactory:
    key = settings.llm.ollama_api_key
    # Same reasoning as llama.cpp: see :func:`_declared_role_models`. Ollama
    # has no gateway in front of it, so the declared names must be real Ollama
    # tags (``qwen3:4b``) rather than gateway aliases — but the mechanism is
    # identical, and leaving the two local factories inconsistent would just be
    # a trap for whoever configures Ollama next.
    return OllamaFactory(
        base_url=settings.llm.ollama_base_url,
        role_models=_declared_role_models(settings),
        default_model=settings.llm.ollama_model,
        api_key=key.get_secret_value() if key is not None else None,
        timeout_seconds=settings.llm.ollama_timeout_seconds,
    )


def _build_llamacpp(settings: Settings) -> LlamaCppFactory:
    key = settings.llm.llamacpp_api_key
    return LlamaCppFactory(
        base_url=settings.llm.llamacpp_base_url,
        role_models=_declared_role_models(settings),
        default_model=settings.llm.llamacpp_model,
        api_key=key.get_secret_value() if key is not None else None,
        timeout_seconds=settings.llm.llamacpp_timeout_seconds,
        role_timeouts=dict(settings.llm.llamacpp_role_timeout_seconds),
    )


def _sdk_available(module: str) -> bool:
    """True when ``module`` can be imported (the provider's SDK is installed)."""
    return sdk_available(module)


# The error of an explicit provider without credentials, in the words of the
# environment variables (``MissingCredentialsError.provider`` picks it).
_MISSING: dict[str, str] = {
    "anthropic": "LLM__PROVIDER=anthropic but ANTHROPIC_API_KEY is unset",
    "openai": "LLM__PROVIDER=openai but OPENAI_API_KEY is unset",
    "foundry": "LLM__PROVIDER=foundry but no Foundry endpoint+key pair is set",
}


def _secret(value: SecretStr | None) -> str | None:
    return value.get_secret_value() if value is not None else None


def _config(settings: Settings) -> LlmConfig:
    """The credentials the decision reads; the factories are built from ``settings``."""
    return LlmConfig(
        # LLMProvider's values are limen-agents' Provider names.
        # `none` non arriva qui: `resolve_llm_factory` lo risolve prima.
        provider=cast(
            "Provider | None",
            settings.llm.provider.value if settings.llm.provider is not None else None,
        ),
        anthropic_api_key=_secret(settings.anthropic_api_key),
        openai_api_key=_secret(settings.openai_api_key),
        azure_endpoint=settings.azure_ai_endpoint,
        azure_api_key=_secret(settings.azure_ai_api_key),
        foundry_anthropic_endpoint=(
            settings.anthropic_foundry_endpoint or settings.foundry_endpoint
        ),
        foundry_anthropic_api_key=_secret(
            settings.anthropic_foundry_api_key or settings.foundry_api_key
        ),
        llamacpp_base_url=settings.llm.llamacpp_base_url,
        # What the local-only check reads (#878): the names the gateway will
        # be asked for, and whether the Ollama endpoint is Ollama Cloud.
        llamacpp_model=settings.llm.llamacpp_model,
        declared_role_models=_declared_role_models(settings),
        ollama_api_key=_secret(settings.llm.ollama_api_key),
        paid_gateway_models=frozenset(settings.llm.anthropic_modelli_gateway),
        local_only=settings.llm.local_only,
    )


def _builders(settings: Settings) -> dict[Provider, Builder]:
    return {
        "anthropic": lambda _c: _build_anthropic(settings),
        "openai": lambda _c: _build_openai(settings),
        "foundry": lambda _c: _build_foundry(settings),
        "ollama": lambda _c: _build_ollama(settings),
        "llamacpp": lambda _c: _build_llamacpp(settings),
    }


def _on_event(settings: Settings) -> Callable[[str, Provider], None]:
    """Log each decision as Limen always has, with its own fields."""

    def emit(event: str, provider: Provider) -> None:
        if event == "llm.resolver.sdk_missing":
            log.warning(event, provider=provider, note="agents group")
        elif event == "llm.resolver.local_only":
            log.info(event, provider=provider, local_only=True)
        elif event == "llm.resolver.fallback":
            log.info(event, provider=provider, base_url=settings.llm.llamacpp_base_url)
        else:
            log.info(event, provider=provider)

    return emit


def resolve_llm_factory(settings: Settings | None = None) -> LlmClientFactory:
    """Return the appropriate factory according to the precedence above.

    Autodetect: a cloud key selects its provider only if the SDK is actually
    installed. Otherwise it falls through: in production the image ships
    without the `agents` group and the local engine (httpx-only, no SDK) is
    the intended one, so a leaked ANTHROPIC_API_KEY must not crash the
    non-authoritative LLM path. An explicit provider is honoured whatever the
    SDK probe says; a missing SDK surfaces later, at client creation.
    """
    s = settings or get_settings()
    if s.llm.provider is LLMProvider.NONE:
        from limen.agents.llm_factory.none import NoModelLlmFactory

        return NoModelLlmFactory()
    try:
        return resolve(
            _config(s),
            builders=_builders(s),
            # Late-bound, so a test that patches ``_sdk_available`` is heard.
            sdk_available=lambda module: _sdk_available(module),
            on_event=_on_event(s),
        )
    except MissingCredentialsError as exc:
        raise LlmFactoryError(_MISSING[exc.provider]) from None
    except LocalOnlyError as exc:
        # A contradiction in the configuration, like a missing credential:
        # it stops the start, it is never resolved by reaching the cloud.
        raise LlmFactoryError(f"LLM__LOCAL_ONLY=true: {exc}") from None
