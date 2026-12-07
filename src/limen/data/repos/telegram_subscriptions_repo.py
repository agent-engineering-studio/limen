"""Iscrizioni al bot Telegram per comune (#838).

Si tiene il ``chat_id`` e il codice ISTAT, mai le coordinate: una posizione
condivisa entra solo in :func:`comune_at` e non si scrive da nessuna parte.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from asyncpg import Record

from limen.data.db import acquire

ALL_HAZARDS: tuple[str, ...] = ("landslide", "flood", "wildfire")


@dataclass(frozen=True, slots=True)
class Comune:
    istat_code: str
    name: str
    aoi_id: str


@dataclass(frozen=True, slots=True)
class ChatPrefs:
    chat_id: int
    hazards: tuple[str, ...]
    min_level: str
    forecasts: bool
    daily_summary: bool


@dataclass(frozen=True, slots=True)
class ComuneStatus:
    istat_code: str
    name: str
    hazard: str
    worst_class: str
    measured: bool


async def comune_at(lon: float, lat: float) -> Comune | None:
    """Il comune che contiene il punto. Il punto non si conserva."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            "SELECT istat_code, name, aoi_id FROM comuni"
            " WHERE ST_Contains(geom, ST_SetSRID(ST_MakePoint($1, $2), 4326)) LIMIT 1",
            lon,
            lat,
        )
    return Comune(r["istat_code"], r["name"], r["aoi_id"]) if r else None


async def search(name: str, limit: int = 8) -> list[Comune]:
    """Per nome: prima l'uguale, poi chi comincia così, poi chi lo contiene."""
    q = name.strip()
    if not q:
        return []
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT istat_code, name, aoi_id FROM comuni
            WHERE name ILIKE '%' || $1 || '%'
            ORDER BY (lower(name) = lower($1)) DESC, (name ILIKE $1 || '%') DESC, name, istat_code
            LIMIT $2
            """,
            q,
            limit,
        )
    return [Comune(r["istat_code"], r["name"], r["aoi_id"]) for r in righe]


async def get_comune(istat_code: str) -> Comune | None:
    async with acquire() as conn:
        r = await conn.fetchrow(
            "SELECT istat_code, name, aoi_id FROM comuni WHERE istat_code = $1", istat_code
        )
    return Comune(r["istat_code"], r["name"], r["aoi_id"]) if r else None


async def ensure_chat(chat_id: int) -> ChatPrefs:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO telegram_chats (chat_id) VALUES ($1) ON CONFLICT DO NOTHING", chat_id
        )
    prefs = await prefs_of(chat_id)
    assert prefs is not None
    return prefs


async def prefs_of(chat_id: int) -> ChatPrefs | None:
    async with acquire() as conn:
        r = await conn.fetchrow("SELECT * FROM telegram_chats WHERE chat_id = $1", chat_id)
    return _prefs(r) if r else None


def _prefs(r: Record) -> ChatPrefs:
    return ChatPrefs(
        chat_id=r["chat_id"],
        hazards=tuple(r["hazards"]),
        min_level=r["min_level"],
        forecasts=r["forecasts"],
        daily_summary=r["daily_summary"],
    )


async def subscribe(chat_id: int, istat_code: str, *, max_municipalities: int) -> str:
    """``added``, ``already`` o ``full`` (la chat ha già il massimo dei comuni)."""
    await ensure_chat(chat_id)
    async with acquire() as conn, conn.transaction():
        # Lo stesso chat_id che scrive due volte insieme non supera il tetto.
        await conn.execute("SELECT 1 FROM telegram_chats WHERE chat_id = $1 FOR UPDATE", chat_id)
        if await conn.fetchval(
            "SELECT 1 FROM telegram_subscriptions WHERE chat_id = $1 AND istat_code = $2",
            chat_id,
            istat_code,
        ):
            return "already"
        n = await conn.fetchval(
            "SELECT count(*) FROM telegram_subscriptions WHERE chat_id = $1", chat_id
        )
        if n >= max_municipalities:
            return "full"
        await conn.execute(
            "INSERT INTO telegram_subscriptions (chat_id, istat_code) VALUES ($1, $2)",
            chat_id,
            istat_code,
        )
    return "added"


async def unsubscribe(chat_id: int, istat_code: str) -> bool:
    async with acquire() as conn:
        out = await conn.execute(
            "DELETE FROM telegram_subscriptions WHERE chat_id = $1 AND istat_code = $2",
            chat_id,
            istat_code,
        )
    return bool(out.endswith(" 1"))


async def subscriptions_of(chat_id: int) -> list[Comune]:
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT c.istat_code, c.name, c.aoi_id
            FROM telegram_subscriptions s JOIN comuni c USING (istat_code)
            WHERE s.chat_id = $1 ORDER BY c.name, c.istat_code
            """,
            chat_id,
        )
    return [Comune(r["istat_code"], r["name"], r["aoi_id"]) for r in righe]


async def delete_chat(chat_id: int) -> bool:
    """``/stop``, o il bot bloccato dall'utente: la chat e le sue iscrizioni."""
    async with acquire() as conn:
        out = await conn.execute("DELETE FROM telegram_chats WHERE chat_id = $1", chat_id)
    return bool(out.endswith(" 1"))


async def set_hazards(chat_id: int, hazards: Iterable[str]) -> ChatPrefs:
    await ensure_chat(chat_id)
    async with acquire() as conn:
        r = await conn.fetchrow(
            "UPDATE telegram_chats SET hazards = $2, updated_at = now()"
            " WHERE chat_id = $1 RETURNING *",
            chat_id,
            [h for h in ALL_HAZARDS if h in set(hazards)],
        )
    return _prefs(r)


async def set_min_level(chat_id: int, level: str) -> ChatPrefs:
    await ensure_chat(chat_id)
    async with acquire() as conn:
        r = await conn.fetchrow(
            "UPDATE telegram_chats SET min_level = $2, updated_at = now()"
            " WHERE chat_id = $1 RETURNING *",
            chat_id,
            level,
        )
    return _prefs(r)


async def toggle(chat_id: int, field: str) -> ChatPrefs:
    if field not in ("forecasts", "daily_summary"):
        raise ValueError(field)
    await ensure_chat(chat_id)
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"UPDATE telegram_chats SET {field} = NOT {field}, updated_at = now()"
            " WHERE chat_id = $1 RETURNING *",
            chat_id,
        )
    return _prefs(r)


async def recipients(istat_codes: Iterable[str], hazard: str) -> list[tuple[ChatPrefs, list[str]]]:
    """Le chat iscritte ad almeno uno dei comuni e che vogliono quel pericolo.

    Per ogni chat, i suoi comuni fra quelli dati. Il livello minimo lo filtra
    il canale, che conosce il livello di ogni comune.
    """
    codes = sorted(set(istat_codes))
    if not codes:
        return []
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT ch.*, array_agg(s.istat_code ORDER BY s.istat_code) AS codes
            FROM telegram_subscriptions s JOIN telegram_chats ch USING (chat_id)
            WHERE s.istat_code = ANY($1::text[]) AND $2 = ANY(ch.hazards)
            GROUP BY ch.chat_id
            ORDER BY ch.chat_id
            """,
            codes,
            hazard,
        )
    return [(_prefs(r), list(r["codes"])) for r in righe]


async def status_of(chat_id: int) -> list[ComuneStatus]:
    """La classe attuale dei comuni della chat, per i pericoli che segue.

    Da ``mv_comune_risk``: un comune senza celle valutate, o senza celle
    misurate, è ``measured = false``, e il bot dice «non misurato», mai
    «nessun pericolo».
    """
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT m.istat_code, m.name, m.hazard_type::text AS hazard, m.worst_class,
                   -- Senza celle valutate il comune non è misurato, anche se la
                   -- vista (che conta lo storico ignoto come misurato) dice sì.
                   (m.measured AND m.n_cells > 0) AS measured
            FROM telegram_subscriptions s
            JOIN telegram_chats ch USING (chat_id)
            JOIN mv_comune_risk m ON m.istat_code = s.istat_code
            WHERE s.chat_id = $1 AND m.hazard_type::text = ANY(ch.hazards)
            ORDER BY m.name, m.istat_code, m.hazard_type
            """,
            chat_id,
        )
    return [
        ComuneStatus(r["istat_code"], r["name"], r["hazard"], r["worst_class"], r["measured"])
        for r in righe
    ]
