"""Le campagne a più fedeltà del laboratorio (#876, migrazione 115).

Una riga di ``lab_campaigns`` tiene lo stato della politica di
``limen_ml.fidelity``; ``lab_campaign_runs`` lega ogni valutazione
(candidato, gradino, sottoinsieme) alla sua corsa in ``esperimenti``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.data.db import acquire
from limen.data.repos import esperimenti_repo


@dataclass(frozen=True, slots=True)
class CampaignRow:
    id: int
    hazard: str
    command: str
    knob: str
    strategy: str
    config_sha256: str
    ladder: dict[str, Any]
    candidates: dict[str, float]
    state: dict[str, Any]
    status: str
    selected: str | None
    selected_on: str | None
    spent_hours: float
    created_by: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CampaignRun:
    candidate: str
    fidelity: str
    subset: str
    experiment_id: int
    reused: bool
    stato: str
    metriche: dict[str, Any] | None
    seconds: float | None
    errore: str | None


_COLUMNS = (
    "id, hazard_type::text AS hazard, command, knob, strategy, config_sha256, ladder,"
    " candidates, state, status, selected, selected_on, spent_hours, created_by,"
    " created_at, updated_at"
)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _row(r: Any) -> CampaignRow:
    return CampaignRow(
        id=r["id"],
        hazard=r["hazard"],
        command=r["command"],
        knob=r["knob"],
        strategy=r["strategy"],
        config_sha256=r["config_sha256"],
        ladder=_json(r["ladder"]),
        candidates={k: float(v) for k, v in _json(r["candidates"]).items()},
        state=_json(r["state"]),
        status=r["status"],
        selected=r["selected"],
        selected_on=r["selected_on"],
        spent_hours=float(r["spent_hours"]),
        created_by=r["created_by"],
        created_at=r["created_at"],
        updated_at=r["updated_at"],
    )


async def create(
    *,
    hazard: str,
    command: str,
    knob: str,
    strategy: str,
    config_sha256: str,
    ladder: dict[str, Any],
    candidates: dict[str, float],
    state: dict[str, Any],
    created_by: str,
) -> int:
    async with acquire() as conn:
        new: int = await conn.fetchval(
            """
            INSERT INTO lab_campaigns (hazard_type, command, knob, strategy, config_sha256,
                                       ladder, candidates, state, created_by)
            VALUES ($1::hazard_type, $2, $3, $4, $5, $6::jsonb, $7::jsonb, $8::jsonb, $9)
            RETURNING id
            """,
            hazard,
            command,
            knob,
            strategy,
            config_sha256,
            json.dumps(ladder),
            json.dumps(candidates),
            json.dumps(state, allow_nan=False),
            created_by,
        )
    return new


async def get(
    campaign_id: int, conn: Any | None = None, *, lock: bool = False
) -> CampaignRow | None:
    sql = f"SELECT {_COLUMNS} FROM lab_campaigns WHERE id = $1" + (" FOR UPDATE" if lock else "")
    if conn is not None:
        r = await conn.fetchrow(sql, campaign_id)
    else:
        async with acquire() as c:
            r = await c.fetchrow(sql, campaign_id)
    return None if r is None else _row(r)


async def listing(limit: int = 50) -> list[CampaignRow]:
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {_COLUMNS} FROM lab_campaigns ORDER BY id DESC LIMIT $1", limit
        )
    return [_row(r) for r in rows]


async def running_ids() -> list[int]:
    async with acquire() as conn:
        rows = await conn.fetch("SELECT id FROM lab_campaigns WHERE status = 'running' ORDER BY id")
    return [int(r["id"]) for r in rows]


async def runs(campaign_id: int, conn: Any) -> list[CampaignRun]:
    rows = await conn.fetch(
        """
        SELECT r.candidate, r.fidelity, r.subset, r.experiment_id, r.reused,
               e.stato, e.metriche, e.errore,
               extract(epoch FROM e.finito_at - e.iniziato_at) AS seconds
        FROM lab_campaign_runs r JOIN esperimenti e ON e.id = r.experiment_id
        WHERE r.campaign_id = $1
        ORDER BY r.created_at, r.subset
        """,
        campaign_id,
    )
    return [
        CampaignRun(
            candidate=r["candidate"],
            fidelity=r["fidelity"],
            subset=r["subset"],
            experiment_id=r["experiment_id"],
            reused=r["reused"],
            stato=r["stato"],
            metriche=_json(r["metriche"]),
            seconds=None if r["seconds"] is None else float(r["seconds"]),
            errore=r["errore"],
        )
        for r in rows
    ]


async def existing_run(conn: Any, identita: str) -> int | None:
    """Una corsa con la stessa identità che non è fallita né annullata (#871)."""
    found: int | None = await conn.fetchval(
        "SELECT id FROM esperimenti WHERE identita = $1"
        " AND stato NOT IN ('fallito', 'annullato') ORDER BY id DESC LIMIT 1",
        identita,
    )
    return found


async def enqueue(
    conn: Any,
    campaign_id: int,
    *,
    candidate: str,
    fidelity: str,
    subset: str,
    nuova: esperimenti_repo.Nuova,
    identita: str,
) -> tuple[int, bool]:
    """La corsa del sottoinsieme: riusata se esiste già, altrimenti in coda."""
    reused = await existing_run(conn, identita)
    experiment_id = reused if reused is not None else await esperimenti_repo.inserisci(conn, nuova)
    await conn.execute(
        """
        INSERT INTO lab_campaign_runs (campaign_id, candidate, fidelity, subset,
                                       experiment_id, reused)
        VALUES ($1, $2, $3, $4, $5, $6)
        """,
        campaign_id,
        candidate,
        fidelity,
        subset,
        experiment_id,
        reused is not None,
    )
    return experiment_id, reused is not None


async def save(
    conn: Any,
    campaign_id: int,
    *,
    state: dict[str, Any],
    status: str,
    selected: str | None,
    selected_on: str | None,
    spent_hours: float,
) -> None:
    await conn.execute(
        """
        UPDATE lab_campaigns
        SET state = $2::jsonb, status = $3, selected = $4, selected_on = $5,
            spent_hours = $6, updated_at = now()
        WHERE id = $1
        """,
        campaign_id,
        json.dumps(state, allow_nan=False),
        status,
        selected,
        selected_on,
        spent_hours,
    )


async def cancel(campaign_id: int) -> list[int]:
    """La campagna si ferma; le corse in coda che ha creato e che nessun'altra
    campagna in corso usa vengono annullate."""
    async with acquire() as conn, conn.transaction():
        done = await conn.execute(
            "UPDATE lab_campaigns SET status = 'cancelled', updated_at = now()"
            " WHERE id = $1 AND status = 'running'",
            campaign_id,
        )
        if not done.endswith(" 1"):
            return []
        rows = await conn.fetch(
            """
            UPDATE esperimenti e SET stato = 'annullato', finito_at = now()
            WHERE e.stato = 'in_coda'
              AND e.id IN (
                SELECT experiment_id FROM lab_campaign_runs
                WHERE campaign_id = $1 AND NOT reused
              )
              -- Una corsa che un'altra campagna in corso ha riusato resta in coda.
              AND NOT EXISTS (
                SELECT 1 FROM lab_campaign_runs o JOIN lab_campaigns c ON c.id = o.campaign_id
                WHERE o.experiment_id = e.id AND o.campaign_id <> $1 AND c.status = 'running'
              )
            RETURNING e.id
            """,
            campaign_id,
        )
    return [int(r["id"]) for r in rows]


__all__ = [
    "CampaignRow",
    "CampaignRun",
    "cancel",
    "create",
    "enqueue",
    "existing_run",
    "get",
    "listing",
    "running_ids",
    "runs",
    "save",
]
