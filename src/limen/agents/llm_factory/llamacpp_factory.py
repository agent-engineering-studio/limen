"""llama.cpp (OpenAI-compatible) factory, over :mod:`limen_agents.llm.selfhosted`.

``llama-server`` — and ``llama-swap`` or the LiteLLM gateway in front of it —
expose ``/v1/chat/completions`` with the OpenAI request/response shape. The
client is limen-agents' own: the request, the HTTP status turned into an error
that names the URL, the model that really answered (``x-litellm-model-name``),
the budget checked on the gateway's paid models and fed after every call.

What Limen adds:

* the transport is Limen's: :func:`fetch_with_retry` on the shared client, so
  the retry policy and the source-health notes are the ones of every other
  integration;
* the paid models are ``LLM__ANTHROPIC_MODELLI_GATEWAY`` and the cap is the
  one of :mod:`limen.agents.llm_factory.budget`;
* the ``llm.usage`` log line, with the reasoning tokens the library does not
  report.

This is the engine of the self-hosted inference server: a single GPU serving
one chat model at a time, with llama-swap loading the requested model on
demand. Claude stays available as an opt-in alternative via ``ANTHROPIC_API_KEY``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import httpx
from limen_agents.llm import selfhosted as _lib
from limen_agents.llm.resolver import LocalOnlyError

from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import ChatClient, ChatMessage
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient, fetch_with_retry

log = get_logger(__name__)

# A request that arrives while llama-swap is loading a different model blocks
# until the swap completes, so this ceiling covers swap + prompt processing +
# generation. On the reference host the GGUFs now sit on striped NVMe and a
# load is seconds, not the ~2 minutes the previous 600 s default was budgeting
# for on spinning disks — the models behind the gateway that serve agent roles
# (fast/chat/extract) are GPU-resident and answer in seconds.
#
# Too high a ceiling is as harmful as too low, in the opposite direction. Too
# low cuts off a healthy model mid-answer. Too high makes a *broken* engine
# indistinguishable from a slow one for as long as the ceiling lasts: the
# caller blocks, times out, falls back to the deterministic path anyway, and
# the only difference the extra wait bought is that you found out later. A role
# deliberately pointed at a slow model gets its own ceiling via
# ``role_timeouts`` rather than raising this one for everybody.
DEFAULT_TIMEOUT_SECONDS = _lib.LLAMACPP_TIMEOUT_S

# Il modello che ha risposto all'ultima chiamata *di questo task*: una
# ContextVar e non un attributo, perché due chat concorrenti sullo stesso
# client non si scambino la risposta (#878).
_effettivo: ContextVar[str | None] = ContextVar("llm_effettivo", default=None)

# I nomi del gateway che hanno risposto con un modello a pagamento senza
# essere in LLM__ANTHROPIC_MODELLI_GATEWAY: il profilo CPU (`litellm.cpu.yaml`)
# manda `fast`, `chat` ed `extract` a Claude, e il resolver non legge la
# configurazione di LiteLLM. Dalla prima risposta in poi il tetto li controlla
# prima di ogni chiamata, per tutta la vita del processo.
_pagati_osservati: set[str] = set()


def a_pagamento(modello: str | None) -> bool:
    """Un nome a pagamento del gateway, o un modello che ha un prezzo (un id Claude)."""
    if not modello:
        return False
    llm = get_settings().llm
    return modello in llm.anthropic_modelli_gateway or llm.costo_usd(modello, 1, 1) is not None


async def _post(
    url: str, payload: Mapping[str, Any], headers: Mapping[str, str] | None, timeout_s: float
) -> httpx.Response:
    """Il ``Post`` di limen-agents sul client condiviso di Limen.

    ``fetch_with_retry`` RESTITUISCE i 4xx non ritentabili invece di sollevarli:
    li trasforma in errore il client della libreria, con l'URL.
    """
    client = await SharedHttpClient.get()
    return await fetch_with_retry(
        "POST",
        url,
        client=client,
        json=dict(payload),
        headers=dict(headers) if headers is not None else None,
        timeout=timeout_s,
    )


class LlamaCppChatClient(_lib.LlamaCppChatClient):
    """llama.cpp o il gateway, con il trasporto e il tetto di Limen."""

    def __init__(
        self,
        base_url: str,
        model: str,
        # llama-server accepts --api-key; when it is not configured the
        # endpoint needs no auth. Same request shape either way.
        api_key: str | None = None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        # Il ruolo che chiama: è l'origine della riga in `spesa_llm`.
        ruolo: str = "?",
    ) -> None:
        llm = get_settings().llm
        super().__init__(
            base_url=base_url,
            model=model,
            api_key=api_key,
            timeout_s=timeout_seconds,
            role=ruolo,
            budget=budget.BUDGET,
            paid_models=frozenset(llm.anthropic_modelli_gateway),
            post=self._posta,
        )
        self._solo_locale = llm.local_only
        #: Il modello che ha risposto all'ultima chat di questo client, per chi
        #: registra una sessione sequenziale (il planner, #870). Chi fa chat
        #: concorrenti sullo stesso client legge la ContextVar, non questo.
        self.effective_model: str | None = None

    @property
    def timeout_seconds(self) -> float:
        return self.timeout_s

    @property
    def ruolo(self) -> str:
        return self.role

    async def _posta(
        self,
        url: str,
        payload: Mapping[str, Any],
        headers: Mapping[str, str] | None,
        timeout_s: float,
    ) -> httpx.Response:
        log.debug(
            "llamacpp.chat", model=self.model, url=url, n_messages=len(payload.get("messages", []))
        )
        resp = await _post(url, payload, headers, timeout_s)
        if resp.status_code < 400:
            _effettivo.set(self._registra_uso(resp))
        return resp

    async def chat(
        self,
        messages: Sequence[ChatMessage],
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: str = "text",
    ) -> str:
        _effettivo.set(None)
        if self.model in _pagati_osservati:
            if self._solo_locale:
                # Già visto rispondere con Claude: con il profilo locale non
                # si richiama, nemmeno sotto il tetto.
                log.error("llm.local_only.violato", model=self.model, effective_model=None)
                raise LocalOnlyError(
                    f"LLM__LOCAL_ONLY=true ma {self.model} va a un modello a pagamento"
                )
            await budget.verifica(self.model)
        try:
            testo = await super().chat(
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format=response_format,
            )
        finally:
            # Anche quando la risposta ha una forma sbagliata: la spesa è già
            # registrata, e il nome deve entrare nel tetto lo stesso.
            effettivo = _effettivo.get()
            self.effective_model = effettivo
            self._annota_se_pagato(effettivo)
        if self._solo_locale and a_pagamento(effettivo):
            # Il resolver ha già rifiutato i nomi a pagamento: qui arriva solo
            # un fallback del gateway verso il cloud. La spesa è registrata
            # (la libreria la scrive prima di restituire), ma la risposta non
            # si usa e l'errore si vede (#878).
            log.error("llm.local_only.violato", model=self.model, effective_model=effettivo)
            raise LocalOnlyError(f"LLM__LOCAL_ONLY=true ma il gateway ha risposto con {effettivo}")
        return testo

    def _annota_se_pagato(self, effettivo: str | None) -> None:
        """Un nome non dichiarato a pagamento che ha risposto con Claude entra
        nel tetto. La prima chiamata è già partita: lo dice il log, perché la
        correzione vera è LLM__ANTHROPIC_MODELLI_GATEWAY."""
        if self.model in self.paid_models or self.model in _pagati_osservati:
            return
        if get_settings().llm.costo_usd(effettivo or "", 1, 1) is None:
            return
        _pagati_osservati.add(self.model)
        log.error(
            "llm.budget.nome_non_dichiarato",
            model=self.model,
            effective_model=effettivo,
            note="aggiungere il nome a LLM__ANTHROPIC_MODELLI_GATEWAY",
        )

    def _registra_uso(self, resp: httpx.Response) -> str | None:
        """I token di ogni risposta, per misurare il costo vero dei modelli a
        pagamento invece di stimarlo: il gateway li riporta nella forma OpenAI
        anche quando dietro c'è Anthropic. Con i token di ragionamento."""
        try:
            data = resp.json()
        except ValueError:
            return None  # la forma sbagliata la segnala il client
        if not isinstance(data, dict):
            return None
        usage = data.get("usage") or {}
        # Il modello che ha risposto davvero, non quello chiesto: con un
        # fallback del gateway `fast-cloud` può essere il `chat` locale.
        effettivo = resp.headers.get("x-litellm-model-name") or str(data.get("model") or "")
        effettivo = effettivo.rsplit("/", 1)[-1] or self.model
        log.info(
            "llm.usage",
            model=self.model,
            effective_model=effettivo,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
            reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        )
        return effettivo


@dataclass
class LlamaCppFactory:  # Implements the LlmClientFactory Protocol structurally
    """Per-role :class:`ChatClient` builder for llama.cpp / llama-swap."""

    base_url: str
    role_models: dict[str, str]
    provider: str = "llamacpp"
    default_model: str = "qwen3.5-9b"
    api_key: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    # Per-role ceiling, keyed by the same labels as ``role_models``. Roles
    # absent here use ``timeout_seconds``.
    role_timeouts: dict[str, float] = field(default_factory=dict)

    def create(self, agent_role: str) -> ChatClient:
        model = self.role_models.get(agent_role, self.default_model)
        return LlamaCppChatClient(
            base_url=self.base_url,
            model=model,
            api_key=self.api_key,
            timeout_seconds=self.role_timeouts.get(agent_role, self.timeout_seconds),
            ruolo=agent_role,
        )
