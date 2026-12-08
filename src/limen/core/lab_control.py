"""La supervisione del laboratorio: pausa, registro delle azioni, token (#884).

L'operatore interviene da terminale (`limen lab ...`) o via MCP: ogni azione
passa da :func:`record_action`. La pausa ferma le corse nuove della coda e il
job del planner; una corsa in corso finisce.
"""

from __future__ import annotations

import hmac
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from limen.core.logging import get_logger
from limen.data.db import acquire

log = get_logger(__name__)

ADMIN_TOKEN_ENV = "MCP_ADMIN_TOKEN"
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


def write_tools_enabled() -> bool:
    return bool(os.environ.get(ADMIN_TOKEN_ENV, "").strip())


def check_token(token: str | None) -> None:
    """A tempo costante; senza `MCP_ADMIN_TOKEN` sul server niente passa."""
    expected = os.environ.get(ADMIN_TOKEN_ENV, "").strip()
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


async def set_paused(paused: bool, actor: str) -> None:
    async with acquire() as conn:
        await conn.execute(
            "UPDATE lab_control SET paused = $1, changed_at = now(), changed_by = $2",
            paused,
            actor,
        )


async def record_action(actor: str, action: str, target: str, detail: Mapping[str, Any]) -> None:
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO lab_actions (actor, action, target, detail)"
            " VALUES ($1, $2, $3, $4::jsonb)",
            actor,
            action,
            target,
            json.dumps(dict(detail), ensure_ascii=False, default=str),
        )
    log.info("lab.action", actor=actor, action=action, target=target)


__all__ = [
    "ADMIN_TOKEN_ENV",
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
