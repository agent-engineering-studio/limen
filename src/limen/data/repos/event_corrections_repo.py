"""Il registro delle correzioni del catalogo della verità (#884, migrazione 128).

Le fonti non si riscrivono mai: :func:`correct_event` valida la correzione
contro le fonti, il registro e i periodi sigillati aperti e scrive una riga in
``event_corrections``, in una transazione. ``catalogo_verita_repo.leggi``
rilegge il registro e ``build_catalogue`` lo applica.

Chi chiama: ``limen lab correct-event`` e lo strumento MCP
``lab_correct_event`` (``actor`` = ``cli:<utente>`` o ``mcp``), più avanti un
job dell'AI del lab (``ai:<job>``).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import asyncpg

from limen.core.catalogo_verita import configurazione
from limen.core.event_corrections import (
    Correction,
    CorrectionField,
    CorrectionRejectedError,
    as_field,
    parse_value,
    plan_correction,
    to_json,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import truth_quality
from limen.data.db import acquire

log = get_logger(__name__)

_SQL_LOAD = """
SELECT c.id, c.hazard_type::text AS hazard, c.event_id, c.field,
       c.new_value::text AS new_value, m.aoi_id
FROM event_corrections c
LEFT JOIN comuni m ON c.field = 'istat_code' AND m.istat_code = c.new_value #>> '{}'
ORDER BY c.at, c.id
"""

_SQL_INSERT = """
INSERT INTO event_corrections (hazard_type, event_id, field, old_value, new_value, reason, actor)
VALUES ($1::hazard_type, $2, $3, $4::jsonb, $5::jsonb, $6, $7)
RETURNING id
"""

_SQL_SEALED = """
SELECT hazard_type::text AS hazard, starts_on FROM lab_holdouts WHERE spent_at IS NULL
"""

# Una correzione alla volta: due scritte insieme vedrebbero lo stesso «prima».
_LOCK = "SELECT pg_advisory_xact_lock(hashtext('event_corrections'))"


async def load(conn: asyncpg.Connection) -> tuple[list[Correction], list[int]]:
    """Le correzioni in ordine di registro, e gli id delle righe che non si leggono.

    Una riga fuori schema si salta con un avviso: non deve fermare ogni misura."""
    now = datetime.now(UTC)
    out: list[Correction] = []
    invalid: list[int] = []
    for r in await conn.fetch(_SQL_LOAD):
        try:
            field = as_field(r["field"])
            out.append(
                Correction(
                    hazard=HazardType(r["hazard"]),
                    event_id=r["event_id"],
                    field=field,
                    value=parse_value(field, json.loads(r["new_value"]), now=now),
                    region=r["aoi_id"],
                    id=r["id"],
                )
            )
        except (CorrectionRejectedError, ValueError) as exc:
            log.warning("event_corrections.invalid", id=r["id"], errore=str(exc))
            invalid.append(r["id"])
    return out, invalid


async def correct_event(
    event_id: str,
    field: CorrectionField,
    new_value: Any,
    reason: str,
    actor: str,
    *,
    hazard: HazardType | None = None,
) -> None:
    """Valida e registra una correzione; :class:`CorrectionRejectedError` se non si può."""
    if not reason.strip():
        raise CorrectionRejectedError("serve un motivo")
    if not actor.strip():
        raise CorrectionRejectedError("serve chi corregge")
    from limen.data.repos import catalogo_verita_repo

    cfg = configurazione()
    tq = truth_quality()
    async with acquire() as conn, conn.transaction():
        await conn.execute(_LOCK)
        reports = await catalogo_verita_repo.segnalazioni(conn)
        corrections, _invalid = await load(conn)
        sealed = {r["hazard"]: r["starts_on"] for r in await conn.fetch(_SQL_SEALED)}
        region: str | None = None
        if field == "istat_code" and isinstance(new_value, str):
            region = await conn.fetchval(
                "SELECT aoi_id FROM comuni WHERE istat_code = $1", new_value.strip()
            )
        planned = plan_correction(
            reports,
            cfg,
            tq,
            corrections,
            event_id,
            field,
            new_value,
            actor=actor,
            region=region,
            now=datetime.now(UTC),
            hazard=hazard,
            sealed=sealed,
        )
        c = planned.correction
        row_id = await conn.fetchval(
            _SQL_INSERT,
            c.hazard.value,
            c.event_id,
            c.field,
            json.dumps(to_json(planned.old_value)),
            json.dumps(to_json(planned.new_value)),
            reason.strip(),
            actor,
        )
    if planned.crosses_holdout:
        log.warning(
            "event_corrections.crosses_holdout",
            id=row_id,
            event_id=c.event_id,
            field=c.field,
            hazard=c.hazard.value,
            actor=actor,
        )
    log.info("event_corrections.recorded", id=row_id, event_id=c.event_id, field=c.field)


__all__ = ["correct_event", "load"]
