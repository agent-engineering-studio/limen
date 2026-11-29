"""Il tetto mensile su Claude, controllato a ogni chiamata (migrazione 083).

Ogni client LLM passa da qui due volte: prima di una chiamata che può finire
su Claude (:func:`verifica`), e dopo ogni chiamata, locale o no, per scriverne
token e costo (:func:`registra`). A tetto raggiunto :func:`verifica` solleva
:class:`BudgetSuperatoError`: i chiamanti la trattano come qualunque guasto del
modello e ripiegano sul testo deterministico, che è l'invariante — mappa e
allerte non dipendono dall'LLM.

Se la spesa non si può leggere la chiamata non parte: un tetto che si apre
quando il database non risponde non è un tetto.

Il conto lo tiene :class:`limen_agents.llm.MonthlyBudget` (la cache di mezzo
minuto, il costo di ogni chiamata, l'errore di scrittura che non perde la
risposta) sopra la tabella ``spesa_llm``; qui restano i nomi di Limen, i suoi
eventi di log (``llm.budget_superato``, ``llm.budget_non_verificabile``) e
:data:`BUDGET`, il ``Budget`` che i client di limen-agents ricevono.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from limen_agents.llm.budget import BudgetExceededError, MonthlyBudget

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.repos import spesa_llm_repo

log = get_logger(__name__)

# La spesa del mese si rilegge al più ogni mezzo minuto: il briefing fa più
# chiamate in fila, e il costo di una sola è centesimi di dollaro.
_CACHE_SECONDI = 30.0


class BudgetSuperatoError(BudgetExceededError):
    """Il tetto mensile su Claude è raggiunto, o la spesa non si può leggere."""


class _SpesaLlm:
    """La tabella ``spesa_llm`` come ``SpendStore`` di limen-agents.

    Il repo si cerca a ogni chiamata, non all'import: i test lo sostituiscono.
    """

    async def month_spend(self) -> Decimal:
        return await spesa_llm_repo.spesa_del_mese()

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


def _nuovo_tetto() -> MonthlyBudget:
    return MonthlyBudget(
        _SpesaLlm(),
        limit_usd=lambda: get_settings().llm.anthropic_budget_mensile_usd,
        cost=_costo,
        cache_s=_CACHE_SECONDI,
    )


_tetto = _nuovo_tetto()


def azzera_cache() -> None:
    """Dimentica la spesa già letta: la prossima verifica la rilegge."""
    global _tetto
    _tetto = _nuovo_tetto()


async def spesa_del_mese() -> Decimal:
    return await _tetto.month_spend()


# `superato` e `verifica` passano da `spesa_del_mese` del modulo, non dal tetto:
# chi la sostituisce (i job nei test) la sostituisce per tutte e due.
async def superato() -> bool:
    return await spesa_del_mese() >= _tetto.limit_usd


async def verifica(modello: str) -> None:
    """Solleva :class:`BudgetSuperatoError` se una chiamata a Claude non deve partire."""
    budget = _tetto.limit_usd
    try:
        spesa = await spesa_del_mese()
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
        raise BudgetSuperatoError(f"tetto mensile di {budget} $ raggiunto, fino al {ripresa}")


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
    return await _tetto.record(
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


#: Il tetto che i client di limen-agents ricevono dalle fabbriche di Limen.
BUDGET = BudgetLimen()
