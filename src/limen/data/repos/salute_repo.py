"""La pagina «Salute» (#408): fonti esterne, celle non misurate, database.

``riversa`` scrive (e solleva: la chiama il battito del worker, che lo
tollera); le letture degradano a un risultato neutro come ogni lettura.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.integrations.salute import Esito

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class RigaFonte:
    fonte: str
    ultimo_ok: datetime | None
    ultimo_errore: datetime | None
    errore: str | None
    stato_http: int | None = None


@dataclass(frozen=True, slots=True)
class Misurate:
    non_misurate: int
    totali: int


async def riversa(esiti: Mapping[str, Esito]) -> None:
    """Fonde il registro del processo in ``salute_fonti``: vince il più recente."""
    if not esiti:
        return
    async with acquire() as conn:
        await conn.executemany(
            """
            INSERT INTO salute_fonti
                (fonte, ultimo_ok, ultimo_errore, errore, last_http_status, aggiornato_il)
            VALUES ($1, $2, $3, $4, $5, now())
            ON CONFLICT (fonte) DO UPDATE SET
                ultimo_ok = GREATEST(salute_fonti.ultimo_ok, EXCLUDED.ultimo_ok),
                ultimo_errore = GREATEST(salute_fonti.ultimo_errore, EXCLUDED.ultimo_errore),
                errore = CASE
                    WHEN EXCLUDED.ultimo_errore IS NOT NULL AND (
                        salute_fonti.ultimo_errore IS NULL
                        OR EXCLUDED.ultimo_errore >= salute_fonti.ultimo_errore)
                    THEN EXCLUDED.errore
                    ELSE salute_fonti.errore END,
                last_http_status = CASE
                    WHEN EXCLUDED.ultimo_errore IS NOT NULL AND (
                        salute_fonti.ultimo_errore IS NULL
                        OR EXCLUDED.ultimo_errore >= salute_fonti.ultimo_errore)
                    THEN EXCLUDED.last_http_status
                    ELSE salute_fonti.last_http_status END,
                aggiornato_il = now()
            """,
            [(f, e.ultimo_ok, e.ultimo_errore, e.errore, e.stato_http) for f, e in esiti.items()],
        )


async def fonti() -> list[RigaFonte]:
    try:
        async with acquire() as conn:
            rows = await conn.fetch(
                "SELECT fonte, ultimo_ok, ultimo_errore, errore, last_http_status FROM salute_fonti"
            )
    except Exception as exc:
        log.warning("integration.degraded", label="salute.fonti", error=str(exc))
        return []
    return [
        RigaFonte(
            r["fonte"], r["ultimo_ok"], r["ultimo_errore"], r["errore"], r["last_http_status"]
        )
        for r in rows
    ]


async def misurate(region: str | None = None) -> dict[str, Misurate]:
    """Per pericolo, le celle dell'ultima valutazione senza il dato dinamico.

    Con ``region`` (un ``aoi_id``) solo le celle di quella regione.
    """
    try:
        async with acquire() as conn:
            if region is None:
                rows = await conn.fetch(
                    """
                    SELECT hazard_type::text AS pericolo,
                           count(*) FILTER (WHERE measured IS FALSE) AS non_misurate,
                           count(*) AS totali
                    FROM latest_risk
                    GROUP BY hazard_type
                    """
                )
            else:
                rows = await conn.fetch(
                    """
                    SELECT lr.hazard_type::text AS pericolo,
                           count(*) FILTER (WHERE lr.measured IS FALSE) AS non_misurate,
                           count(*) AS totali
                    FROM latest_risk lr
                    JOIN grid_cells g ON g.id = lr.cell_id
                    WHERE g.aoi_id = $1
                    GROUP BY lr.hazard_type
                    """,
                    region,
                )
    except Exception as exc:
        log.warning("integration.degraded", label="salute.misurate", error=str(exc))
        return {}
    return {r["pericolo"]: Misurate(int(r["non_misurate"]), int(r["totali"])) for r in rows}


async def comuni_misurati(region: str | None = None) -> dict[str, Misurate]:
    """Per pericolo, i comuni del rollup con celle valutate ma nessuna misurata.

    ``mv_comune_risk.measured`` è falso anche per un comune senza celle valutate:
    quello non è «non misurato», è «non valutato», e resta fuori da entrambi i
    conteggi.
    """
    try:
        async with acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT hazard_type::text AS pericolo,
                       count(*) FILTER (WHERE NOT measured) AS non_misurate,
                       count(*) AS totali
                FROM mv_comune_risk
                WHERE n_cells > 0 AND ($1::text IS NULL OR aoi_id = $1)
                GROUP BY hazard_type
                """,
                region,
            )
    except Exception as exc:
        log.warning("integration.degraded", label="salute.comuni_misurati", error=str(exc))
        return {}
    return {r["pericolo"]: Misurate(int(r["non_misurate"]), int(r["totali"])) for r in rows}


async def dimensione_db_gb() -> float | None:
    try:
        async with acquire() as conn:
            byte = await conn.fetchval("SELECT pg_database_size(current_database())")
    except Exception as exc:
        log.warning("integration.degraded", label="salute.db_size", error=str(exc))
        return None
    return round(int(byte) / 1e9, 1)
