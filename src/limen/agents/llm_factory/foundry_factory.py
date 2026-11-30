"""Microsoft Foundry factory.

Two Foundry surfaces are supported:

* **Azure OpenAI on Foundry** — same wire format as OpenAI, accessed via
  the ``AZURE_AI_ENDPOINT`` + ``AZURE_AI_API_KEY`` env vars.
* **Anthropic on Foundry** — Claude served from Foundry, accessed via
  ``ANTHROPIC_FOUNDRY_ENDPOINT`` + ``ANTHROPIC_FOUNDRY_API_KEY``.

Both ultimately speak the same chat-completions shape, so we reuse the
OpenAI SDK with a custom ``base_url`` for the Azure OpenAI flavour, and
the Anthropic SDK with a custom ``base_url`` for the Claude flavour.

The Azure OpenAI client is limen-agents' own. The Claude one stays here: the
library's raises on an empty or cut answer, while on Foundry Limen has always
returned whatever text came back, and it keeps doing so.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from limen_agents.llm import openai as _openai
from limen_agents.llm.anthropic import system_and_body, tool_body, tool_definitions
from limen_agents.llm.base import ToolCall, ToolMessage, ToolSpec, ToolTurn
from limen_agents.llm.foundry import FOUNDRY_CLAUDE_MAX_TOKENS
from pydantic import SecretStr

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import (
    ChatClient,
    ChatMessage,
    LlmFactoryError,
)
from limen.core.logging import get_logger

log = get_logger(__name__)


class FoundryAzureOpenAIChatClient(_openai.OpenAIChatClient):
    """Azure OpenAI on Foundry: limen-agents' OpenAI client on the Foundry endpoint."""

    def __init__(self, endpoint: str, api_key: SecretStr, model: str) -> None:
        super().__init__(api_key=api_key.get_secret_value(), model=model, base_url=endpoint)

    @property
    def endpoint(self) -> str:
        return self.base_url or ""


@dataclass
class FoundryAnthropicChatClient:  # Implements the ChatClient Protocol structurally
    endpoint: str
    api_key: SecretStr
    model: str
    # Il ruolo che chiama: è l'origine della riga in `spesa_llm`.
    ruolo: str = "?"

    def __post_init__(self) -> None:
        try:
            from anthropic import AsyncAnthropic
        except ImportError as e:  # pragma: no cover
            raise LlmFactoryError(
                "Foundry (Anthropic) factory requires the 'agents' dependency group: "
                "`uv sync --group agents`."
            ) from e
        self._client = AsyncAnthropic(
            api_key=self.api_key.get_secret_value(),
            base_url=self.endpoint.rstrip("/"),
        )

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        # Accepted for Protocol parity, never sent: since 2026-10-21 the
        # Messages API rejects `temperature` on every model with a 400.
        temperature: float = 0.0,  # noqa: ARG002
        max_tokens: int | None = None,
        response_format: str = "text",  # noqa: ARG002
    ) -> str:
        system, body = system_and_body(messages)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": body,
            "max_tokens": max_tokens or FOUNDRY_CLAUDE_MAX_TOKENS,
        }
        if system:
            kwargs["system"] = system
        log.debug("foundry.anthropic.chat", model=self.model, n_messages=len(messages))
        await budget.verifica(self.model)
        response = await self._client.messages.create(**kwargs)
        await budget.registra(
            origine=self.ruolo,
            modello=self.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        parts: list[str] = []
        for block in response.content:
            text = getattr(block, "text", None)
            if text:
                parts.append(str(text))
        return "".join(parts)

    async def chat_with_tools(
        self,
        messages: Sequence[ToolMessage],
        tools: Sequence[ToolSpec],
        *,
        max_tokens: int | None = None,
        tool_choice: Literal["auto", "none"] = "auto",
        # The Messages API has no JSON mode: the prompt asks for the JSON.
        response_format: Literal["text", "json_object"] = "text",  # noqa: ARG002
    ) -> ToolTurn:
        """One Messages call with ``tools`` (the analyst's tool path, #781 fase 2).

        The same request as limen-agents' Claude client, on the Foundry
        endpoint and with the Foundry cap; the monthly budget is checked before
        and fed after, as in :meth:`chat`.
        """
        system, body = tool_body(messages)
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": body,
            "max_tokens": max_tokens or FOUNDRY_CLAUDE_MAX_TOKENS,
            "tools": tool_definitions(tools),
            "tool_choice": {"type": tool_choice},
        }
        if system:
            kwargs["system"] = system
        log.debug("foundry.anthropic.chat_with_tools", model=self.model, n_tools=len(tools))
        await budget.verifica(self.model)
        response = await self._client.messages.create(**kwargs)
        await budget.registra(
            origine=self.ruolo,
            modello=self.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        text = "".join(
            str(block.text) for block in response.content if getattr(block, "type", None) == "text"
        )
        calls = tuple(
            ToolCall(
                id=str(block.id),
                name=str(block.name),
                arguments=block.input if isinstance(block.input, dict) else {},
                error=None if isinstance(block.input, dict) else "arguments are not an object",
            )
            for block in response.content
            if getattr(block, "type", None) == "tool_use"
        )
        return ToolTurn(
            text=text,
            tool_calls=calls,
            stop_reason=str(response.stop_reason or ""),
            raw=list(response.content),
        )


@dataclass
class FoundryFactory:  # Implements the LlmClientFactory Protocol structurally
    """Builds the right Foundry client based on which credentials are set.

    If both Anthropic-on-Foundry and Azure-OpenAI-on-Foundry credentials
    are provided, **Anthropic wins** (consistent with the global precedence).
    """

    role_models: dict[str, str]
    provider: str = "foundry"
    azure_endpoint: str | None = None
    azure_api_key: SecretStr | None = None
    anthropic_endpoint: str | None = None
    anthropic_api_key: SecretStr | None = None
    default_model: str = "gpt-4o-mini"

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        if self.anthropic_endpoint and self.anthropic_api_key:
            return FoundryAnthropicChatClient(
                endpoint=self.anthropic_endpoint,
                api_key=self.anthropic_api_key,
                model=model,
                ruolo=agent_role,
            )
        if self.azure_endpoint and self.azure_api_key:
            return FoundryAzureOpenAIChatClient(
                endpoint=self.azure_endpoint,
                api_key=self.azure_api_key,
                model=model,
            )
        raise LlmFactoryError(
            "FoundryFactory was constructed without any concrete endpoint+key pair"
        )
