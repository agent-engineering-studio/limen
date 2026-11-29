"""Vendor-agnostic chat-client Protocols, from :mod:`limen_agents.llm.base`.

The intent is *minimal*: every executor + agent code path only depends
on :class:`ChatClient`. Provider SDKs (Anthropic, OpenAI, …) live behind
concrete factories that lazily import their dependencies.

The classes are limen-agents' own: a ``ChatMessage`` built here is the one the
library's clients read, and ``LlmFactoryError`` raised there is caught here.
"""

from __future__ import annotations

from limen_agents.llm.base import (
    ChatClient,
    ChatMessage,
    LlmClientFactory,
    LlmFactoryError,
    Role,
)

__all__ = ["ChatClient", "ChatMessage", "LlmClientFactory", "LlmFactoryError", "Role"]
