"""Token e spesa di ogni chiamata LLM — migrazione 083."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from limen.data.db import acquire


async def registra(
    *,
    origine: str,
    riferimento: str | None,
    modello: str,
    input_tokens: int,
    output_tokens: int,
    costo_usd: Decimal,
) -> None:
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO spesa_llm
                (origine, riferimento, modello, input_tokens, output_tokens, costo_usd)
            VALUES ($1, $2, $3, $4, $5, $6)
            """,
            origine,
            riferimento,
            modello,
            input_tokens,
            output_tokens,
            costo_usd,
        )


async def spesa_del_mese() -> Decimal:
    """Il totale del mese solare in corso, in UTC."""
    async with acquire() as conn:
        totale = await conn.fetchval(
            """
            SELECT coalesce(sum(costo_usd), 0)
            FROM spesa_llm
            WHERE registrata_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            """
        )
    return Decimal(totale)


_DEL_MESE = "registrata_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"


async def spesa_del_mese_dei_modelli(modelli: Collection[str]) -> Decimal:
    """Il totale del mese dei soli ``modelli``, con o senza prefisso del provider."""
    async with acquire() as conn:
        totale = await conn.fetchval(
            f"""
            SELECT coalesce(sum(costo_usd), 0)
            FROM spesa_llm
            WHERE {_DEL_MESE}
              AND regexp_replace(modello, '^.*/', '') = ANY($1::text[])
            """,
            list(modelli),
        )
    return Decimal(totale)


async def spesa_per_fornitore(modelli_openai: Collection[str]) -> dict[str, Decimal]:
    """La spesa del mese divisa fra i due tetti: OpenAI, e tutto il resto su Claude.

    Il resto comprende i nomi del gateway e i modelli locali (che costano zero):
    è com'era prima che ci fosse OpenAI.
    """
    totale = await spesa_del_mese()
    openai = await spesa_del_mese_dei_modelli(modelli_openai)
    return {"anthropic": totale - openai, "openai": openai}


async def budget_exceeded(
    limit_usd: Decimal, openai_limit_usd: Decimal, modelli_openai: Collection[str]
) -> bool:
    """Vero se la spesa del mese ha raggiunto uno dei due tetti.

    La stessa regola di ``llm_factory/budget.py`` (spesa >= tetto), per chi
    legge lo stato senza importare la fabbrica (l'API).
    """
    spesa = await spesa_per_fornitore(modelli_openai)
    return spesa["anthropic"] >= limit_usd or spesa["openai"] >= openai_limit_usd


@dataclass(frozen=True, slots=True)
class Consumo:
    """Token e richieste di un gruppo (un giorno, un modello, un'origine)."""

    chiave: str
    richieste: int
    input_tokens: int
    output_tokens: int
    costo_usd: Decimal


async def consumi_del_mese(per: str) -> list[Consumo]:
    """Il mese in corso raggruppato per ``giorno``, ``modello`` o ``origine``."""
    colonna = {
        "giorno": "to_char(registrata_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')",
        "modello": "modello",
        "origine": "origine",
    }[per]
    async with acquire() as conn:
        righe = await conn.fetch(
            f"""
            SELECT {colonna} AS chiave, count(*) AS richieste,
                   coalesce(sum(input_tokens), 0) AS input_tokens,
                   coalesce(sum(output_tokens), 0) AS output_tokens,
                   coalesce(sum(costo_usd), 0) AS costo_usd
            FROM spesa_llm
            WHERE {_DEL_MESE}
            GROUP BY 1
            ORDER BY 1
            """
        )
    return [
        Consumo(
            chiave=r["chiave"],
            richieste=r["richieste"],
            input_tokens=r["input_tokens"],
            output_tokens=r["output_tokens"],
            costo_usd=Decimal(r["costo_usd"]),
        )
        for r in righe
    ]


def primo_del_mese_prossimo(oggi: date) -> date:
    return date(oggi.year + oggi.month // 12, oggi.month % 12 + 1, 1)


async def ultimo_modello(origini: Sequence[str], da: datetime, a: datetime) -> str | None:
    """Il modello dell'ultima chiamata di quelle ``origini`` fra ``da`` e ``a``.

    È il modello che ha risposto davvero (con un ripiego del gateway può non
    essere quello del ruolo); ``None`` se nella finestra non c'è chiamata."""
    async with acquire() as conn:
        modello: str | None = await conn.fetchval(
            "SELECT modello FROM spesa_llm WHERE origine = ANY($1::text[])"
            " AND registrata_at >= $2 AND registrata_at <= $3"
            " ORDER BY registrata_at DESC LIMIT 1",
            list(origini),
            da,
            a,
        )
    return modello


async def token_giornalieri(giorni: int) -> list[tuple[date, str, int]]:
    """Token (in + out) per giorno UTC e origine negli ultimi ``giorni``. Mai dollari."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT (registrata_at AT TIME ZONE 'UTC')::date AS giorno, origine,
                   coalesce(sum(input_tokens + output_tokens), 0) AS token
            FROM spesa_llm
            WHERE registrata_at >= now() - make_interval(days => $1)
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
            giorni,
        )
    return [(r["giorno"], str(r["origine"]), int(r["token"])) for r in righe]
