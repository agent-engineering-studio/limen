"""OpenAI chat-completions factory, over :mod:`limen_agents.llm.openai`.

Limen gives the library client the key as a ``SecretStr``, the calling role as
``ruolo`` (the origin of the ``spesa_llm`` row) and its own monthly cap on
OpenAI (:data:`limen.agents.llm_factory.budget.BUDGET_OPENAI`): an id without
a price in ``LLM__OPENAI_PREZZI_USD_MTOK`` is refused before the call.

On the official API (no ``base_url``) the request is adapted to the GPT-6
reasoning models: ``max_completion_tokens`` instead of ``max_tokens``, with the
room their reasoning needs, no ``temperature``, ``reasoning_effort`` low (none
where the model takes tools only without reasoning), and an empty or cut answer
is a model failure, as on Claude.

The SDK is imported when a client is built: the package imports without it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, cast

from limen_agents.llm import openai as _lib
from pydantic import SecretStr

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import ChatClient, ChatMessage, LlmFactoryError
from limen.core.logging import get_logger

log = get_logger(__name__)

#: Il ragionamento consuma il tetto d'uscita prima del testo: con i 1000 token
#: che chiede l'estrattore una risposta poteva tornare vuota e pagata (come
#: Haiku, #488). OpenAI consiglia di riservarne almeno 25.000; si paga solo
#: quello che il modello scrive.
_MAX_COMPLETION_TOKENS = 25_000
#: I ruoli riformulano numeri già calcolati: serve poco ragionamento.
_SFORZO = "low"
#: Modelli che sulle chat completions accettano gli strumenti solo con
#: `reasoning_effort: none` (scheda del modello, 12/12/2026).
_STRUMENTI_SENZA_RAGIONAMENTO = frozenset({"gpt-6-luna"})
#: I motivi di fine che lasciano una risposta inutilizzabile.
_TAGLIATA = frozenset({"length", "content_filter"})


class _Completamenti:
    """``chat.completions`` dell'SDK, con la richiesta adattata ai modelli che ragionano."""

    def __init__(self, sdk: Any, model: str) -> None:
        self._sdk = sdk
        self._model = model
        self.motivo: str | None = None

    async def create(self, **kwargs: Any) -> Any:
        kwargs.pop("temperature", None)
        richiesti = kwargs.pop("max_tokens", None) or 0
        kwargs["max_completion_tokens"] = max(richiesti, _MAX_COMPLETION_TOKENS)
        con_strumenti = "tools" in kwargs and self._model in _STRUMENTI_SENZA_RAGIONAMENTO
        kwargs["reasoning_effort"] = "none" if con_strumenti else _SFORZO
        risposta = await self._sdk.chat.completions.create(**kwargs)
        self.motivo = str(getattr(risposta.choices[0], "finish_reason", "") or "")
        return risposta


class OpenAIChatClient(_lib.OpenAIChatClient):
    """Chat completions on OpenAI, or on an OpenAI-compatible ``base_url``."""

    def __init__(
        self, api_key: SecretStr, model: str, base_url: str | None = None, ruolo: str = "?"
    ) -> None:
        super().__init__(
            api_key=api_key.get_secret_value(),
            model=model,
            base_url=base_url,
            role=ruolo,
            budget=budget.BUDGET_OPENAI,
        )
        self._completamenti: _Completamenti | None = None
        if base_url is None:
            self._completamenti = _Completamenti(self._client, model)
            sdk = SimpleNamespace(chat=SimpleNamespace(completions=self._completamenti))
            self._client = cast(Any, sdk)

    @property
    def ruolo(self) -> str:
        return self.role

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: str = "text",
    ) -> str:
        testo = await super().chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
        )
        motivo = self._completamenti.motivo if self._completamenti is not None else None
        # Una risposta vuota o tagliata non è una risposta: il chiamante la
        # tratta come un guasto del modello e scrive il suo ripiego.
        if motivo in _TAGLIATA or not testo.strip():
            log.warning(
                "openai.risposta_inutilizzabile", model=self.model, role=self.role, stop=motivo
            )
            raise LlmFactoryError(f"{self.model}: no usable text (finish_reason={motivo})")
        return testo


@dataclass
class OpenAIFactory:  # Implements the LlmClientFactory Protocol structurally
    api_key: SecretStr
    role_models: dict[str, str]
    provider: str = "openai"
    default_model: str = "gpt-6-luna"
    base_url: str | None = None

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        return OpenAIChatClient(
            api_key=self.api_key, model=model, base_url=self.base_url, ruolo=agent_role
        )
