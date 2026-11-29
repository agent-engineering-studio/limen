"""OpenAI chat-completions factory, over :mod:`limen_agents.llm.openai`.

Limen gives the library client the key as a ``SecretStr`` and no budget: the
monthly cap of :mod:`limen.agents.llm_factory.budget` is on Claude only.
The SDK is imported when a client is built: the package imports without it.
"""

from __future__ import annotations

from dataclasses import dataclass

from limen_agents.llm import openai as _lib
from pydantic import SecretStr

from limen.agents.llm_factory.base import ChatClient


class OpenAIChatClient(_lib.OpenAIChatClient):
    """Chat completions on OpenAI, or on an OpenAI-compatible ``base_url``."""

    def __init__(self, api_key: SecretStr, model: str, base_url: str | None = None) -> None:
        super().__init__(api_key=api_key.get_secret_value(), model=model, base_url=base_url)

    def __repr__(self) -> str:
        return f"OpenAIChatClient(model={self.model!r}, base_url={self.base_url!r})"


@dataclass
class OpenAIFactory:  # Implements the LlmClientFactory Protocol structurally
    api_key: SecretStr
    role_models: dict[str, str]
    provider: str = "openai"
    default_model: str = "gpt-4o-mini"
    base_url: str | None = None

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        return OpenAIChatClient(api_key=self.api_key, model=model, base_url=self.base_url)
