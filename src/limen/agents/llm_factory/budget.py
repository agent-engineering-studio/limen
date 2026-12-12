"""I tetti mensili su Claude e su OpenAI, controllati a ogni chiamata (migrazione 083).

Ogni client LLM passa da qui due volte: prima di una chiamata che può finire
su un modello a pagamento (:func:`verifica`), e dopo ogni chiamata, locale o
no, per scriverne token e costo (:func:`registra`). A tetto raggiunto
:func:`verifica` solleva :class:`BudgetSuperatoError`: i chiamanti la trattano
come qualunque guasto del modello e ripiegano sul testo deterministico, che è
l'invariante — mappa e allerte non dipendono dall'LLM.

I tetti sono due, uno per fornitore: ``LLM__ANTHROPIC_BUDGET_MENSILE_USD`` su
Claude (e sui nomi del gateway, com'era) e ``LLM__OPENAI_BUDGET_MENSILE_USD``
su OpenAI. Un modello va sul tetto del listino in cui sta
(:meth:`~limen.config.settings.LLMSettings.fornitore`); la spesa di OpenAI non
consuma quella di Claude.

Se la spesa non si può leggere la chiamata non parte: un tetto che si apre
quando il database non risponde non è un tetto. Per OpenAI, un id che non sta
nel listino non parte nemmeno lui (:data:`BUDGET_OPENAI`): un costo che non si
sa calcolare non si ferma.

Il conto lo tiene :class:`limen_agents.llm.MonthlyBudget` (la cache di mezzo
minuto, il costo di ogni chiamata, l'errore di scrittura che non perde la
risposta) sopra la tabella ``spesa_llm``; qui restano i nomi di Limen, i suoi
eventi di log (``llm.budget_superato``, ``llm.budget_non_verificabile``,
``llm.budget.modello_senza_prezzo``) e i ``Budget`` che i client di
limen-agents ricevono.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from limen_agents.llm.budget import BudgetExceededError, MonthlyBudget

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.repos import spesa_llm_repo

log = get_logger(__name__)

Fornitore = Literal["anthropic", "openai"]

# La spesa del mese si rilegge al più ogni mezzo minuto: il briefing fa più
# chiamate in fila, e il costo di una sola è centesimi di dollaro.
_CACHE_SECONDI = 30.0


class BudgetSuperatoError(BudgetExceededError):
    """Un tetto mensile è raggiunto, la spesa non si può leggere, o il modello non ha prezzo."""


class _SpesaLlm:
    """La tabella ``spesa_llm`` come ``SpendStore`` di limen-agents, per un fornitore.

    Il repo si cerca a ogni chiamata, non all'import: i test lo sostituiscono.
    """

    def __init__(self, fornitore: Fornitore) -> None:
        self._fornitore = fornitore

    async def month_spend(self) -> Decimal:
        modelli_openai = get_settings().llm.openai_prezzi_usd_mtok
        spesa = await spesa_llm_repo.spesa_per_fornitore(modelli_openai)
        return spesa[self._fornitore]

    async def record(
        self,
        *,
        origin: str,
        reference: str | None,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: Decimal,
    ) -> None:
        await spesa_llm_repo.registra(
            origine=origin,
            riferimento=reference,
            modello=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            costo_usd=cost_usd,
        )


def _costo(modello: str, input_tokens: int, output_tokens: int, batch: bool) -> Decimal | None:
    return get_settings().llm.costo_usd(modello, input_tokens, output_tokens, batch=batch)


def _nuovo_tetto(fornitore: Fornitore = "anthropic") -> MonthlyBudget:
    def limite() -> Decimal:
        llm = get_settings().llm
        if fornitore == "openai":
            return llm.openai_budget_mensile_usd
        return llm.anthropic_budget_mensile_usd

    return MonthlyBudget(
        _SpesaLlm(fornitore), limit_usd=limite, cost=_costo, cache_s=_CACHE_SECONDI
    )


_tetto = _nuovo_tetto("anthropic")
_tetto_openai = _nuovo_tetto("openai")


def azzera_cache() -> None:
    """Dimentica la spesa già letta: la prossima verifica la rilegge."""
    global _tetto, _tetto_openai
    _tetto = _nuovo_tetto("anthropic")
    _tetto_openai = _nuovo_tetto("openai")


def _fornitore(modello: str) -> Fornitore:
    # Un nome senza listino (un nome del gateway) resta sul tetto di Claude, com'era.
    return "openai" if get_settings().llm.fornitore(modello) == "openai" else "anthropic"


async def spesa_del_mese() -> Decimal:
    """La spesa del mese sul tetto di Claude."""
    return await _tetto.month_spend()


async def spesa_openai_del_mese() -> Decimal:
    """La spesa del mese sul tetto di OpenAI."""
    return await _tetto_openai.month_spend()


# `superato` e `verifica` passano dalle funzioni del modulo, non dai tetti:
# chi le sostituisce (i job nei test) le sostituisce per tutte e due.
async def superato() -> bool:
    return await spesa_del_mese() >= _tetto.limit_usd


async def verifica(modello: str) -> None:
    """Solleva :class:`BudgetSuperatoError` se una chiamata a pagamento non deve partire."""
    leggi: Callable[[], Awaitable[Decimal]]
    if _fornitore(modello) == "openai":
        budget, leggi, etichetta = _tetto_openai.limit_usd, spesa_openai_del_mese, " OpenAI"
    else:
        budget, leggi, etichetta = _tetto.limit_usd, spesa_del_mese, ""
    try:
        spesa = await leggi()
    except Exception as exc:
        log.warning("llm.budget_non_verificabile", model=modello, error=type(exc).__name__)
        raise BudgetSuperatoError("spesa del mese non leggibile") from exc
    if spesa >= budget:
        ripresa = spesa_llm_repo.primo_del_mese_prossimo(datetime.now(UTC).date())
        log.warning(
            "llm.budget_superato",
            model=modello,
            spesa_usd=str(spesa),
            budget_usd=str(budget),
            ripresa=ripresa.isoformat(),
        )
        raise BudgetSuperatoError(
            f"tetto mensile{etichetta} di {budget} $ raggiunto, fino al {ripresa}"
        )


async def verifica_openai(modello: str) -> None:
    """Come :func:`verifica`, e in più rifiuta un id OpenAI senza prezzo nel listino."""
    if get_settings().llm.fornitore(modello) != "openai":
        log.warning("llm.budget.modello_senza_prezzo", model=modello, provider="openai")
        raise BudgetSuperatoError(
            f"{modello}: senza prezzo in LLM__OPENAI_PREZZI_USD_MTOK, la chiamata non parte"
        )
    await verifica(modello)


async def registra(
    *,
    origine: str,
    modello: str,
    input_tokens: int,
    output_tokens: int,
    batch: bool = False,
    riferimento: str | None = None,
) -> Decimal:
    """Scrive la chiamata e ne restituisce il costo (zero per un modello locale).

    Un errore qui non fa perdere la risposta, che è già pagata: lo dice il log.
    """
    tetto = _tetto_openai if _fornitore(modello) == "openai" else _tetto
    return await tetto.record(
        origin=origine,
        model=modello,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        batch=batch,
        reference=riferimento,
    )


class BudgetLimen:
    """Il ``Budget`` di limen-agents sopra :func:`verifica` e :func:`registra`.

    Le due funzioni si cercano nel modulo a ogni chiamata, così chi le
    sostituisce (i test) le sostituisce anche per i client della libreria.
    """

    async def check(self, model: str) -> None:
        await verifica(model)

    async def record(
        self,
        *,
        origin: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        batch: bool = False,
        reference: str | None = None,
    ) -> Decimal:
        return await registra(
            origine=origin,
            modello=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            batch=batch,
            riferimento=reference,
        )


class BudgetOpenAI(BudgetLimen):
    """Il ``Budget`` dei client OpenAI: un modello senza prezzo non parte."""

    async def check(self, model: str) -> None:
        await verifica_openai(model)


#: Il tetto che i client di limen-agents ricevono dalle fabbriche di Limen.
BUDGET = BudgetLimen()
#: Quello dei client OpenAI (:mod:`limen.agents.llm_factory.openai_factory`).
BUDGET_OPENAI = BudgetOpenAI()
