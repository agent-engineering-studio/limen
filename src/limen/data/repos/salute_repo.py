"""La pagina «Salute» (#408): fonti esterne, celle non misurate, database.

``riversa`` scrive (e solleva: la chiama il battito del worker, che lo
tollera); lo storico in ``source_health_events`` (134) è un'aggiunta che non
la fa mai fallire. Le letture degradano a un risultato neutro come ogni lettura.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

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
class GiornoFonte:
    """Un giorno (ora italiana) dello storico di una fonte.

    I conteggi sono battiti del worker con quell'esito, non chiamate: il
    registro tiene solo l'ultimo successo e l'ultimo errore fra due battiti.
    """

    giorno: date
    ok: int
    errori: int


@dataclass(frozen=True, slots=True)
class ErroreFonte:
    quando: datetime
    stato_http: int | None
    dettaglio: str | None


@dataclass(frozen=True, slots=True)
class StoricoFonte:
    giorni: list[GiornoFonte]
    #: Gli errori più recenti della finestra, dal più nuovo.
    errori: list[ErroreFonte]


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
    await _accoda_storico(esiti)


def _eventi(esiti: Mapping[str, Esito]) -> list[tuple[str, datetime, str, int | None, str | None]]:
    righe: list[tuple[str, datetime, str, int | None, str | None]] = []
    for fonte, e in esiti.items():
        if e.ultimo_ok is not None:
            righe.append((fonte, e.ultimo_ok, "ok", None, None))
        if e.ultimo_errore is not None:
            righe.append((fonte, e.ultimo_errore, "error", e.stato_http, e.errore))
    return righe


async def _accoda_storico(esiti: Mapping[str, Esito]) -> None:
    """Lo storico è un di più: se non si scrive, ``salute_fonti`` resta aggiornata."""
    righe = _eventi(esiti)
    if not righe:
        return
    try:
        async with acquire() as conn:
            await conn.executemany(
                """
                INSERT INTO source_health_events (source, at, outcome, http_status, detail)
                VALUES ($1, $2, $3, $4, $5)
                """,
                righe,
            )
    except Exception as exc:
        log.warning("salute.storico.failed", error=str(exc), error_type=type(exc).__name__)


async def storico(fonte: str, giorni: int, max_errori: int = 20) -> StoricoFonte:
    """Gli ultimi ``giorni`` giorni italiani di una fonte, oggi compreso, anche vuoti."""
    try:
        async with acquire() as conn:
            rows = await conn.fetch(
                """
                WITH g AS (
                    SELECT (now() AT TIME ZONE 'Europe/Rome')::date - k AS giorno
                    FROM generate_series(0, $2::int - 1) AS k
                )
                SELECT g.giorno,
                       count(e.id) FILTER (WHERE e.outcome = 'ok') AS ok,
                       count(e.id) FILTER (WHERE e.outcome = 'error') AS errori
                FROM g
                LEFT JOIN source_health_events e
                  ON e.source = $1
                 AND (e.at AT TIME ZONE 'Europe/Rome')::date = g.giorno
                 AND e.at >= now() - ($2::int + 1) * interval '1 day'
                GROUP BY g.giorno
                ORDER BY g.giorno
                """,
                fonte,
                giorni,
            )
            errori = await conn.fetch(
                """
                SELECT at, http_status, detail
                FROM source_health_events
                WHERE source = $1 AND outcome = 'error'
                  AND at >= now() - $2::int * interval '1 day'
                ORDER BY at DESC
                LIMIT $3
                """,
                fonte,
                giorni,
                max_errori,
            )
    except Exception as exc:
        log.warning("integration.degraded", label="salute.storico", error=str(exc))
        return StoricoFonte([], [])
    return StoricoFonte(
        [GiornoFonte(r["giorno"], int(r["ok"]), int(r["errori"])) for r in rows],
        [ErroreFonte(r["at"], r["http_status"], r["detail"]) for r in errori],
    )


async def purga_storico(giorni: int) -> int:
    """Retention dello storico: un DELETE, come per ``job_runs`` (poche migliaia
    di righe al giorno)."""
    try:
        async with acquire() as conn:
            status = await conn.execute(
                "DELETE FROM source_health_events WHERE at < now() - $1::int * interval '1 day'",
                giorni,
            )
    except Exception as exc:
        log.warning("integration.degraded", label="salute.purga_storico", error=str(exc))
        return 0
    return int(status.split()[-1]) if status else 0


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
