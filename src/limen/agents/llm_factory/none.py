"""Il «nessun modello»: `LLM__PROVIDER=none`, per i servizi senza AI (Task 5).

`limen-core`, l'API e l'MCP non hanno chiavi, ma il resolver ripiega sul
gateway locale: senza questo, un job notturno o `run_monitor` racconterebbero
comunque. Qui ogni chiamata solleva `LlmFactoryError`, e i nodi e gli agenti
ripiegano sul testo deterministico — che è comunque ciò che entra negli allarmi.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from limen.agents.llm_factory.base import ChatClient, ChatMessage, LlmFactoryError


@dataclass
class NoModelChatClient:
    model: str = "none"

    async def chat(
        self,
        messages: Sequence[ChatMessage],  # noqa: ARG002
        *,
        temperature: float = 0.0,  # noqa: ARG002
        max_tokens: int | None = None,  # noqa: ARG002
        response_format: str = "text",  # noqa: ARG002
    ) -> str:
        raise LlmFactoryError("LLM__PROVIDER=none: questo servizio non parla con un modello")


@dataclass
class NoModelLlmFactory:
    provider: str = "none"

    def create(self, agent_role: str) -> ChatClient:  # noqa: ARG002
        return NoModelChatClient()


__all__ = ["NoModelChatClient", "NoModelLlmFactory"]
