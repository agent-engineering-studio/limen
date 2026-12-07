"""L'holdout sigillato del laboratorio e il registro delle esposizioni (#873, migrazione 109).

Prima di far partire una corsa il runner scrive qui la finestra di date che
leggerà. Se la corsa tara qualcosa (un backtest) e la finestra tocca il periodo
sigillato del suo pericolo, consuma un tentativo finale; a budget esaurito la
corsa non parte. Il conteggio è per esperimento: ripetere una corsa caduta non
spende un secondo tentativo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from limen.core.lab import ExposureWindow, overlaps
from limen.data.db import acquire


class HoldoutExhaustedError(RuntimeError):
    """Il periodo sigillato del pericolo non ha più tentativi finali."""


@dataclass(frozen=True, slots=True)
class Holdout:
    id: int
    hazard_type: str
    starts_on: date
    ends_on: date | None
    final_attempt_budget: int
    final_attempts_used: int


async def register_exposure(
    experiment_id: int,
    attempt: int,
    command: str,
    hazard: str | None,
    region: str | None,
    window: ExposureWindow,
) -> bool:
    """Registra la finestra della corsa; ritorna se è un tentativo finale.

    Solleva :class:`HoldoutExhaustedError`, senza scrivere niente, quando la
    corsa tarerebbe sul periodo sigillato e il budget è finito."""
    async with acquire() as conn, conn.transaction():
        # Un lock consultivo per pericolo invece di FOR UPDATE: il ruolo
        # `limen_lab` (migrazione 110) legge `lab_holdouts` e non può
        # aggiornarla, e FOR UPDATE chiede il privilegio UPDATE.
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('limen-lab-holdout:' || $1::text))",
            hazard or "",
        )
        row = (
            await conn.fetchrow(
                """
                SELECT id, starts_on, ends_on, final_attempt_budget
                FROM lab_holdouts
                WHERE hazard_type = $1::hazard_type AND spent_at IS NULL
                """,
                hazard,
            )
            if hazard
            else None
        )
        holdout_id: int | None = None
        final = False
        if row is not None and overlaps(window, row["starts_on"], row["ends_on"]):
            holdout_id = row["id"]
            if window.tuning:
                gia = await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM lab_exposures"
                    " WHERE holdout_id = $1 AND experiment_id = $2 AND final_attempt)",
                    holdout_id,
                    experiment_id,
                )
                if not gia:
                    usati = await conn.fetchval(
                        "SELECT count(DISTINCT experiment_id) FROM lab_exposures"
                        " WHERE holdout_id = $1 AND final_attempt",
                        holdout_id,
                    )
                    if usati >= row["final_attempt_budget"]:
                        raise HoldoutExhaustedError(
                            f"periodo sigillato {hazard} dal {row['starts_on']}: "
                            f"{usati}/{row['final_attempt_budget']} tentativi finali usati"
                        )
                final = True
        await conn.execute(
            """
            INSERT INTO lab_exposures (experiment_id, attempt, command, hazard_type,
                                       region, starts_on, ends_on, holdout_id, final_attempt)
            VALUES ($1, $2, $3, $4::hazard_type, $5, $6, $7, $8, $9)
            """,
            experiment_id,
            attempt,
            command,
            hazard,
            region,
            window.starts_on,
            window.ends_on,
            holdout_id,
            final,
        )
    return final


async def open_holdouts() -> list[Holdout]:
    """I periodi sigillati aperti, con i tentativi finali già spesi."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT h.id, h.hazard_type::text AS hazard_type, h.starts_on, h.ends_on,
                   h.final_attempt_budget,
                   count(DISTINCT e.experiment_id) FILTER (WHERE e.final_attempt) AS used
            FROM lab_holdouts h
            LEFT JOIN lab_exposures e ON e.holdout_id = h.id
            WHERE h.spent_at IS NULL
            GROUP BY h.id
            ORDER BY h.hazard_type
            """
        )
    return [
        Holdout(
            r["id"],
            r["hazard_type"],
            r["starts_on"],
            r["ends_on"],
            r["final_attempt_budget"],
            r["used"],
        )
        for r in rows
    ]
