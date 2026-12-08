"""La supervisione del laboratorio: pausa, registro delle azioni, token (#884).

L'operatore interviene da terminale (`limen lab ...`) o via MCP: ogni azione
passa da :func:`record_action`. La pausa ferma le corse nuove della coda e il
job del planner; una corsa in corso finisce.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import acquire

log = get_logger(__name__)

TOKEN_REFUSED = "token di amministrazione assente o non valido"


@dataclass(frozen=True)
class Esito:
    """Il risultato di un'azione dell'operatore, uguale per CLI e MCP."""

    code: int
    message: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.code == 0

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "code": self.code, "message": self.message, "error": self.error}


class AdminAuthError(Exception):
    """Token assente o sbagliato: lo stesso testo, per non dire quale dei due."""


def _expected() -> str:
    token = get_settings().lab.admin_token
    return token.get_secret_value().strip() if token else ""


def write_tools_enabled() -> bool:
    return bool(_expected())


def check_token(token: str | None) -> None:
    """A tempo costante; senza `LAB__ADMIN_TOKEN` sul server niente passa."""
    expected = _expected()
    given = (token or "").encode()
    # Si confronta sempre, anche col token vuoto: stessa strada per ogni rifiuto.
    if not expected or not hmac.compare_digest(given, expected.encode()):
        raise AdminAuthError(TOKEN_REFUSED)


async def state() -> dict[str, Any]:
    async with acquire() as conn:
        row = await conn.fetchrow("SELECT paused, changed_at, changed_by FROM lab_control")
    if row is None:
        return {"paused": False, "changed_at": None, "changed_by": None}
    return {
        "paused": bool(row["paused"]),
        "changed_at": row["changed_at"].isoformat(),
        "changed_by": row["changed_by"],
    }


async def is_paused() -> bool:
    async with acquire() as conn:
        return bool(await conn.fetchval("SELECT paused FROM lab_control"))


async def _insert_action(
    conn: Any, actor: str, action: str, target: str, detail: Mapping[str, Any]
) -> None:
    await conn.execute(
        "INSERT INTO lab_actions (actor, action, target, detail) VALUES ($1, $2, $3, $4::jsonb)",
        actor,
        action,
        target,
        json.dumps(dict(detail), ensure_ascii=False, default=str),
    )


async def set_paused(
    paused: bool,
    actor: str,
    *,
    action: tuple[str, str, Mapping[str, Any]] | None = None,
) -> None:
    """Cambia la pausa; con ``action`` (azione, bersaglio, dettaglio) la riga del registro
    è nella stessa transazione: o ci sono entrambe o nessuna.

    Il dettaglio della riga porta lo stato di prima (``previous``: pausa, quando e
    chi l'aveva cambiata), letto sotto lock: dal registro si ricostruisce chi ha
    tolto la pausa di chi, come per le altre azioni del laboratorio."""
    async with acquire() as conn, conn.transaction():
        before = await conn.fetchrow(
            "SELECT paused, changed_at, changed_by FROM lab_control FOR UPDATE"
        )
        await conn.execute(
            "UPDATE lab_control SET paused = $1, changed_at = now(), changed_by = $2",
            paused,
            actor,
        )
        if action is not None:
            name, target, detail = action
            previous = (
                None
                if before is None
                else {
                    "paused": bool(before["paused"]),
                    "changed_at": before["changed_at"].isoformat(),
                    "changed_by": before["changed_by"],
                }
            )
            await _insert_action(conn, actor, name, target, {**detail, "previous": previous})
    if action is not None:
        log.info("lab.action", actor=actor, action=action[0], target=action[1])


async def record_action(actor: str, action: str, target: str, detail: Mapping[str, Any]) -> None:
    async with acquire() as conn:
        await _insert_action(conn, actor, action, target, detail)
    log.info("lab.action", actor=actor, action=action, target=target)


__all__ = [
    "TOKEN_REFUSED",
    "AdminAuthError",
    "Esito",
    "check_token",
    "is_paused",
    "record_action",
    "set_paused",
    "state",
    "write_tools_enabled",
]
