"""Registro dei parametri del laboratorio e audit (#880, migrazione 111).

Le transizioni passano tutte da qui, ognuna in una transazione con un lock
consultivo per (pericolo, tipo):

- ``propose``: una versione nuova, ``proposed``;
- ``record``: una decisione nell'audit (anche in prova), e ``rejected`` se è un rifiuto;
- ``activate``: compare-and-swap sulla versione attiva attesa. Se nel frattempo
  è cambiata, :class:`ActiveVersionChangedError` e niente cambia;
- ``rollback``: la versione attiva va in ``rolled_back`` e torna attiva la sua
  precedente (o nessuna: i valori di oggi).

Un crash a metà non lascia stati misti: ogni transizione è una transazione, e
l'indice unico parziale impedisce due versioni attive.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.core.parameter_promotion import Decision, params_sha256
from limen.data.db import acquire


class ActiveVersionChangedError(RuntimeError):
    """La versione attiva non è quella attesa: un'altra transizione è arrivata prima."""


@dataclass(frozen=True, slots=True)
class ParameterVersion:
    id: int
    hazard: str
    kind: str
    params: dict[str, Any]
    params_sha256: str
    status: str
    source_experiment_id: int | None
    gate: dict[str, Any] | None
    previous_id: int | None
    created_at: datetime
    activated_at: datetime | None
    ended_at: datetime | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "hazard": self.hazard,
            "kind": self.kind,
            "params": self.params,
            "params_sha256": self.params_sha256,
            "status": self.status,
            "source_experiment_id": self.source_experiment_id,
            "gate": self.gate,
            "previous_id": self.previous_id,
            "created_at": self.created_at.isoformat(),
            "activated_at": self.activated_at.isoformat() if self.activated_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
        }


_COLUMNS = (
    "id, hazard_type::text AS hazard, kind, params, params_sha256, status, "
    "source_experiment_id, gate, previous_id, created_at, activated_at, ended_at"
)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _row(r: Any) -> ParameterVersion:
    return ParameterVersion(
        id=r["id"],
        hazard=r["hazard"],
        kind=r["kind"],
        params=_json(r["params"]),
        params_sha256=r["params_sha256"],
        status=r["status"],
        source_experiment_id=r["source_experiment_id"],
        gate=_json(r["gate"]),
        previous_id=r["previous_id"],
        created_at=r["created_at"],
        activated_at=r["activated_at"],
        ended_at=r["ended_at"],
    )


async def _lock(conn: Any, hazard: str, kind: str) -> None:
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext('limen-lab-params:' || $1 || ':' || $2))",
        hazard,
        kind,
    )


async def _audit(
    conn: Any,
    version_id: int | None,
    hazard: str,
    kind: str,
    action: str,
    *,
    dry_run: bool,
    actor: str,
    reasons: Sequence[str] = (),
    checks: Mapping[str, bool | None] | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO lab_parameter_audit
            (version_id, hazard_type, kind, action, dry_run, actor, reasons, checks)
        VALUES ($1, $2::hazard_type, $3, $4, $5, $6, $7::jsonb, $8::jsonb)
        """,
        version_id,
        hazard,
        kind,
        action,
        dry_run,
        actor,
        json.dumps(list(reasons)),
        None if checks is None else json.dumps(dict(checks)),
    )


async def propose(
    hazard: str,
    kind: str,
    params: Mapping[str, Any],
    *,
    source_experiment_id: int | None,
    gate: Mapping[str, Any] | None,
    actor: str,
) -> ParameterVersion:
    """Registra una proposta; la stessa dallo stesso esperimento torna quella già registrata."""
    sha = params_sha256(kind, params)
    async with acquire() as conn, conn.transaction():
        await _lock(conn, hazard, kind)
        r = await conn.fetchrow(
            f"""
            INSERT INTO lab_parameter_versions
                (hazard_type, kind, params, params_sha256, source_experiment_id, gate)
            VALUES ($1::hazard_type, $2, $3::jsonb, $4, $5, $6::jsonb)
            ON CONFLICT (source_experiment_id, params_sha256) DO NOTHING
            RETURNING {_COLUMNS}
            """,
            hazard,
            kind,
            json.dumps(dict(params)),
            sha,
            source_experiment_id,
            None if gate is None else json.dumps(dict(gate)),
        )
        if r is None:
            r = await conn.fetchrow(
                f"SELECT {_COLUMNS} FROM lab_parameter_versions"
                " WHERE source_experiment_id IS NOT DISTINCT FROM $1 AND params_sha256 = $2",
                source_experiment_id,
                sha,
            )
            return _row(r)
        await _audit(conn, r["id"], hazard, kind, "propose", dry_run=False, actor=actor)
    return _row(r)


async def record(version: ParameterVersion, decision: Decision, *, actor: str) -> None:
    """La decisione nell'audit; un rifiuto chiude la proposta (``rejected``).

    Un'attivazione non passa da qui ma da :func:`activate`."""
    async with acquire() as conn, conn.transaction():
        await _lock(conn, version.hazard, version.kind)
        if decision.action == "reject":
            await conn.execute(
                "UPDATE lab_parameter_versions SET status = 'rejected', ended_at = now()"
                " WHERE id = $1 AND status = 'proposed'",
                version.id,
            )
        await _audit(
            conn,
            version.id,
            version.hazard,
            version.kind,
            decision.action,
            dry_run=decision.dry_run,
            actor=actor,
            reasons=decision.reasons,
            checks=decision.checks,
        )


async def activate(
    version: ParameterVersion,
    *,
    expected_active_id: int | None,
    actor: str,
    checks: Mapping[str, bool | None] | None = None,
) -> None:
    """Rende attiva ``version`` se l'attiva è ancora ``expected_active_id``."""
    async with acquire() as conn, conn.transaction():
        await _lock(conn, version.hazard, version.kind)
        current = await conn.fetchval(
            "SELECT id FROM lab_parameter_versions"
            " WHERE hazard_type = $1::hazard_type AND kind = $2 AND status = 'active'",
            version.hazard,
            version.kind,
        )
        if current != expected_active_id:
            raise ActiveVersionChangedError(
                f"attiva {current}, attesa {expected_active_id}: nessun cambio"
            )
        if current is not None:
            await conn.execute(
                "UPDATE lab_parameter_versions SET status = 'retired', ended_at = now()"
                " WHERE id = $1",
                current,
            )
        done = await conn.execute(
            "UPDATE lab_parameter_versions"
            " SET status = 'active', activated_at = now(), previous_id = $2"
            " WHERE id = $1 AND status = 'proposed'",
            version.id,
            current,
        )
        if done != "UPDATE 1":
            raise ActiveVersionChangedError(f"la versione {version.id} non è più una proposta")
        await _audit(
            conn,
            version.id,
            version.hazard,
            version.kind,
            "activate",
            dry_run=False,
            actor=actor,
            checks=checks,
        )


async def rollback(
    hazard: str,
    kind: str,
    *,
    reasons: Sequence[str],
    actor: str,
    expected_active_id: int | None = None,
) -> int | None:
    """Toglie la versione attiva e rimette la precedente; ritorna l'id della nuova attiva.

    Senza versione attiva non fa niente e ritorna ``None``. Con
    ``expected_active_id`` è un compare-and-swap: se l'attiva è un'altra (una
    nuova attivazione è arrivata dopo la misura) :class:`ActiveVersionChangedError`
    e niente cambia. La precedente riparte con ``activated_at`` a adesso: la
    sua finestra di conferma ricomincia, non si rimisura sulle righe vecchie."""
    async with acquire() as conn, conn.transaction():
        await _lock(conn, hazard, kind)
        r = await conn.fetchrow(
            "SELECT id, previous_id FROM lab_parameter_versions"
            " WHERE hazard_type = $1::hazard_type AND kind = $2 AND status = 'active'",
            hazard,
            kind,
        )
        if expected_active_id is not None and (r is None or r["id"] != expected_active_id):
            raise ActiveVersionChangedError(
                f"attiva {None if r is None else r['id']}, attesa {expected_active_id}:"
                " nessun rollback"
            )
        if r is None:
            return None
        await conn.execute(
            "UPDATE lab_parameter_versions SET status = 'rolled_back', ended_at = now()"
            " WHERE id = $1",
            r["id"],
        )
        restored: int | None = None
        if r["previous_id"] is not None:
            restored = await conn.fetchval(
                "UPDATE lab_parameter_versions SET status = 'active', ended_at = NULL,"
                " activated_at = now() WHERE id = $1 AND status = 'retired' RETURNING id",
                r["previous_id"],
            )
        await _audit(
            conn,
            r["id"],
            hazard,
            kind,
            "rollback",
            dry_run=False,
            actor=actor,
            reasons=[*reasons, f"torna attiva: {restored or 'nessuna (valori di oggi)'}"],
        )
    return restored


async def active(hazard: str, kind: str) -> ParameterVersion | None:
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"SELECT {_COLUMNS} FROM lab_parameter_versions"
            " WHERE hazard_type = $1::hazard_type AND kind = $2 AND status = 'active'",
            hazard,
            kind,
        )
    return None if r is None else _row(r)


async def by_id(version_id: int) -> ParameterVersion | None:
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"SELECT {_COLUMNS} FROM lab_parameter_versions WHERE id = $1", version_id
        )
    return None if r is None else _row(r)


async def proposed(hazard: str, kind: str) -> list[ParameterVersion]:
    """Le proposte ancora aperte del pericolo e del tipo, la più vecchia prima."""
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_COLUMNS} FROM lab_parameter_versions"
            " WHERE hazard_type = $1::hazard_type AND kind = $2 AND status = 'proposed'"
            " ORDER BY id",
            hazard,
            kind,
        )
    return [_row(r) for r in rows]


async def last_change_at(hazard: str, kind: str) -> datetime | None:
    """L'ultima attivazione o rollback eseguiti (non in prova)."""
    async with acquire() as conn:
        value: datetime | None = await conn.fetchval(
            "SELECT max(at) FROM lab_parameter_audit"
            " WHERE hazard_type = $1::hazard_type AND kind = $2"
            " AND action IN ('activate', 'rollback') AND NOT dry_run",
            hazard,
            kind,
        )
    return value


async def versions(limit: int = 100) -> list[ParameterVersion]:
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_COLUMNS} FROM lab_parameter_versions ORDER BY id DESC LIMIT $1", limit
        )
    return [_row(r) for r in rows]


async def audit(limit: int = 200) -> list[dict[str, Any]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, version_id, hazard_type::text AS hazard, kind, action, dry_run, actor,"
            " reasons, checks, at FROM lab_parameter_audit ORDER BY id DESC LIMIT $1",
            limit,
        )
    return [
        {
            "id": r["id"],
            "version_id": r["version_id"],
            "hazard": r["hazard"],
            "kind": r["kind"],
            "action": r["action"],
            "dry_run": r["dry_run"],
            "actor": r["actor"],
            "reasons": _json(r["reasons"]),
            "checks": _json(r["checks"]),
            "at": r["at"].isoformat(),
        }
        for r in rows
    ]
