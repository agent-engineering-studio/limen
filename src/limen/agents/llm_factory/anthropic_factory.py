"""Anthropic Claude factory, over :mod:`limen_agents.llm.anthropic`.

The client is limen-agents' own (the call, the wide ``max_tokens`` that Haiku
5.5's thinking needs, ``effort: low``, no ``temperature``, the empty or cut
answer raised as :class:`LlmFactoryError`); Limen gives it the key as a
``SecretStr``, the calling role as ``ruolo`` and the monthly cap of
:mod:`limen.agents.llm_factory.budget`.

The SDK is imported when a client is built: the package imports without it.
"""

from __future__ import annotations

from dataclasses import dataclass

from limen_agents.llm import anthropic as _lib
from pydantic import SecretStr

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import ChatClient

#: Haiku 5.5 e i modelli successivi pensano sempre (thinking adattivo), e il
#: ragionamento consuma `max_tokens` prima del testo: a 1024 il Briefing
#: tornava con zero parole e 1024 token pagati (#488).
_MAX_TOKENS_PREDEFINITO = _lib.DEFAULT_MAX_TOKENS
#: I ruoli narrativi riformulano numeri già calcolati: non serve ragionare a lungo.
_SFORZO = _lib.EFFORT


class AnthropicChatClient(_lib.AnthropicChatClient):
    """Claude, con la chiave di Limen e il suo tetto di spesa."""

    def __init__(self, api_key: SecretStr, model: str, ruolo: str = "?") -> None:
        # Il ruolo che chiama: è l'origine della riga in `spesa_llm`.
        super().__init__(
            api_key=api_key.get_secret_value(), model=model, role=ruolo, budget=budget.BUDGET
        )

    @property
    def ruolo(self) -> str:
        return self.role

    def __repr__(self) -> str:
        # La chiave è una `str` nel client della libreria: fuori dal repr.
        return f"AnthropicChatClient(model={self.model!r}, ruolo={self.role!r})"


@dataclass
class AnthropicFactory:  # Implements the LlmClientFactory Protocol structurally
    api_key: SecretStr
    role_models: dict[str, str]
    provider: str = "anthropic"
    default_model: str = "claude-haiku-4-5"

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        return AnthropicChatClient(api_key=self.api_key, model=model, ruolo=agent_role)
