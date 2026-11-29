"""Ollama (OpenAI-compatible) factory, over :mod:`limen_agents.llm.selfhosted`.

Ollama exposes an ``/v1/chat/completions`` endpoint that mimics the OpenAI
shape. The client is limen-agents' own; Limen gives it its transport,
:func:`fetch_with_retry` on the shared client. No SDK dependency. Suited for
the Aruba VPS deployment where Ollama runs as a sibling container.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from limen_agents.llm import selfhosted as _lib

from limen.agents.llm_factory.base import ChatClient
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient, fetch_with_retry

log = get_logger(__name__)

# Generation can take minutes on local models — the shared client's default
# read timeout is far too short for a full briefing.
DEFAULT_TIMEOUT_SECONDS = _lib.OLLAMA_TIMEOUT_S


async def _post(
    url: str, payload: Mapping[str, Any], headers: Mapping[str, str] | None, timeout_s: float
) -> httpx.Response:
    """Il ``Post`` di limen-agents sul client condiviso di Limen."""
    client = await SharedHttpClient.get()
    log.debug("ollama.chat", model=payload.get("model"), url=url)
    return await fetch_with_retry(
        "POST",
        url,
        client=client,
        json=dict(payload),
        headers=dict(headers) if headers is not None else None,
        timeout=timeout_s,
    )


class OllamaChatClient(_lib.OllamaChatClient):
    """Ollama sull'host (senza chiave) o Ollama Cloud (una chiave bearer)."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        super().__init__(
            base_url=base_url, model=model, api_key=api_key, timeout_s=timeout_seconds, post=_post
        )

    @property
    def timeout_seconds(self) -> float:
        return self.timeout_s

    def __repr__(self) -> str:
        return (
            f"OllamaChatClient(base_url={self.base_url!r}, model={self.model!r}, "
            f"timeout_seconds={self.timeout_s!r})"
        )


@dataclass
class OllamaFactory:  # Implements the LlmClientFactory Protocol structurally
    """Per-role :class:`ChatClient` builder for Ollama."""

    base_url: str
    role_models: dict[str, str]
    provider: str = "ollama"
    default_model: str = "qwen2.5:32b"
    api_key: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        return OllamaChatClient(
            base_url=self.base_url,
            model=model,
            api_key=self.api_key,
            timeout_seconds=self.timeout_seconds,
        )
