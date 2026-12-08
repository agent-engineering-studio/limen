"""La prova prospettica in ombra delle proposte del laboratorio (#876, migrazione 126).

La scrive il comando ``prospective-shadow``; ``lab_params`` legge l'ultima
riga di una versione e la passa a ``parameter_promotion.decide``.
"""

from __future__ import annotations

from datetime import datetime

from limen.core.parameter_promotion import ProspectiveEvidence
from limen.data.db import acquire


async def insert(
    version_id: int,
    hazard: str,
    evidence: ProspectiveEvidence,
    *,
    measured_to: datetime,
    reference_version_id: int | None,
) -> int:
    async with acquire() as conn:
        new_id: int = await conn.fetchval(
            """
            INSERT INTO lab_prospective_evidence
                (version_id, reference_version_id, hazard_type, measured_from, measured_to,
                 events, episodes, lead_recall, reference_lead_recall, load, reference_load)
            VALUES ($1, $2, $3::hazard_type, $4, $5, $6, $7, $8, $9, $10, $11)
            RETURNING id
            """,
            version_id,
            reference_version_id,
            hazard,
            evidence.measured_from,
            measured_to,
            evidence.events,
            evidence.episodes,
            evidence.lead_recall,
            evidence.reference_lead_recall,
            evidence.load,
            evidence.reference_load,
        )
    return new_id


async def latest(version_id: int, reference_version_id: int | None) -> ProspectiveEvidence | None:
    """L'ultima evidenza della versione, se misurata contro ``reference_version_id``.

    Se l'ultima misura ha un altro riferimento (la versione attiva è cambiata
    dopo), non vale: ``None``, e la proposta resta in attesa della prossima."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            """
            SELECT reference_version_id, measured_from, events, episodes,
                   lead_recall, reference_lead_recall, load, reference_load
            FROM lab_prospective_evidence
            WHERE version_id = $1
            ORDER BY computed_at DESC, id DESC
            LIMIT 1
            """,
            version_id,
        )
    if r is None or r["reference_version_id"] != reference_version_id:
        return None
    return ProspectiveEvidence(
        events=r["events"],
        episodes=r["episodes"],
        lead_recall=r["lead_recall"],
        reference_lead_recall=r["reference_lead_recall"],
        load=r["load"],
        reference_load=r["reference_load"],
        measured_from=r["measured_from"],
    )


__all__ = ["insert", "latest"]
