"""Il registro delle correzioni del catalogo della verità (#884, migrazione 128).

Le fonti non si riscrivono mai: :func:`correct_event` valida la correzione
contro il catalogo come lo vede oggi una misura (doppioni tolti, correzioni già
applicate) e scrive una riga in ``event_corrections``, in una transazione.
``catalogo_verita_repo.leggi`` rilegge il registro e ``build_catalogue`` lo
applica.

Chi chiama: ``limen lab correct-event`` e lo strumento MCP
``lab_correct_event`` (``actor`` = ``cli:<utente>`` o ``mcp``), più avanti un
job dell'AI del lab (``ai:<job>``).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import asyncpg

from limen.core.catalogo_verita import configurazione, deduplica
from limen.core.event_corrections import (
    Correction,
    CorrectionField,
    CorrectionRejectedError,
    as_field,
    from_json,
    plan_correction,
    to_json,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import acquire

log = get_logger(__name__)

_SQL_LOAD = """
SELECT c.hazard_type::text AS hazard, c.event_id, c.field, c.new_value::text AS new_value,
       m.aoi_id
FROM event_corrections c
LEFT JOIN comuni m ON c.field = 'istat_code' AND m.istat_code = c.new_value #>> '{}'
ORDER BY c.at, c.id
"""

_SQL_INSERT = """
INSERT INTO event_corrections (hazard_type, event_id, field, old_value, new_value, reason, actor)
VALUES ($1::hazard_type, $2, $3, $4::jsonb, $5::jsonb, $6, $7)
RETURNING id
"""

# Una correzione alla volta: due scritte insieme vedrebbero lo stesso «prima».
_LOCK = "SELECT pg_advisory_xact_lock(hashtext('event_corrections'))"


async def load(conn: asyncpg.Connection) -> list[Correction]:
    """Le correzioni in ordine di registro, col comune nuovo collocato nella sua regione."""
    out: list[Correction] = []
    for r in await conn.fetch(_SQL_LOAD):
        field = as_field(r["field"])
        out.append(
            Correction(
                hazard=HazardType(r["hazard"]),
                event_id=r["event_id"],
                field=field,
                value=from_json(field, json.loads(r["new_value"])),
                region=r["aoi_id"],
            )
        )
    return out


async def correct_event(
    event_id: str,
    field: CorrectionField,
    new_value: Any,
    reason: str,
    actor: str,
) -> None:
    """Valida e registra una correzione; :class:`CorrectionRejectedError` se non si può."""
    if not reason.strip():
        raise CorrectionRejectedError("serve un motivo")
    if not actor.strip():
        raise CorrectionRejectedError("serve chi corregge")
    from limen.data.repos import catalogo_verita_repo

    cfg = configurazione()
    async with acquire() as conn, conn.transaction():
        await conn.execute(_LOCK)
        events = deduplica(await catalogo_verita_repo.segnalazioni(conn), cfg)
        corrections = await load(conn)
        region: str | None = None
        if field == "istat_code" and new_value is not None:
            region = await conn.fetchval(
                "SELECT aoi_id FROM comuni WHERE istat_code = $1", str(new_value).strip()
            )
        planned = plan_correction(
            events,
            corrections,
            event_id,
            field,
            new_value,
            region=region,
            now=datetime.now(UTC),
        )
        row_id = await conn.fetchval(
            _SQL_INSERT,
            planned.correction.hazard.value,
            event_id,
            planned.correction.field,
            json.dumps(to_json(planned.old_value)),
            json.dumps(to_json(planned.new_value)),
            reason.strip(),
            actor,
        )
    log.info(
        "event_corrections.recorded",
        id=row_id,
        event_id=event_id,
        field=field,
        actor=actor,
    )


__all__ = ["correct_event", "load"]
