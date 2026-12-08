"""Le decisioni del decisore AI del laboratorio e il loro esito (migrazione 131).

Una riga per (soggetto, decisione): :func:`record` rieseguito sullo stesso
soggetto non ne scrive una seconda. L'esito parte ``pending`` e lo chiude
:func:`set_outcome` quando si sa (rollback, corsa GO o NO-GO, finestra
superata). :func:`recent` è la lettura pubblica: niente dollari, niente prove.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.core.lab_decider import OutcomeInput, PastDecision
from limen.core.lab_review import declares_gate
from limen.data.db import acquire

#: I campi pubblici, nell'ordine della risposta dell'API.
PUBLIC_FIELDS = (
    "id",
    "decided_at",
    "subject_kind",
    "subject_id",
    "subject_label",
    "decision",
    "rationale_it",
    "gate_passed",
    "model",
    "outcome",
    "outcome_at",
    "outcome_note",
)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


@dataclass(frozen=True, slots=True)
class NewDecision:
    subject_kind: str
    subject_id: int
    subject_label: str
    decision: str
    rationale_it: str
    actor: str
    hazard: str | None = None
    region: str | None = None
    evidence: Mapping[str, Any] | None = None
    gate_passed: bool | None = None
    confidence: float | None = None
    model: str | None = None
    llm_spend_id: int | None = None


async def record(d: NewDecision) -> int | None:
    """La decisione; ``None`` se lo stesso soggetto ha già la stessa decisione."""
    async with acquire() as conn:
        new_id: int | None = await conn.fetchval(
            """
            INSERT INTO lab_ai_decisions
                (subject_kind, subject_id, subject_label, hazard_type, region, decision,
                 rationale_it, evidence, gate_passed, confidence, model, llm_spend_id, actor)
            VALUES ($1, $2, $3, $4::hazard_type, $5, $6, $7, $8::jsonb, $9, $10, $11, $12, $13)
            ON CONFLICT (subject_kind, subject_id, decision) DO NOTHING
            RETURNING id
            """,
            d.subject_kind,
            d.subject_id,
            d.subject_label,
            d.hazard,
            d.region,
            d.decision,
            d.rationale_it,
            json.dumps(dict(d.evidence or {}), ensure_ascii=False, default=str),
            d.gate_passed,
            d.confidence,
            d.model,
            d.llm_spend_id,
            d.actor,
        )
    return new_id


async def recent(limit: int = 50) -> list[dict[str, Any]]:
    """Le ultime decisioni, dalla più recente, con i soli campi pubblici."""
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {', '.join(PUBLIC_FIELDS)} FROM lab_ai_decisions"
            " ORDER BY decided_at DESC, id DESC LIMIT $1",
            limit,
        )
    return [
        {
            k: (r[k].isoformat() if k in ("decided_at", "outcome_at") and r[k] else r[k])
            for k in PUBLIC_FIELDS
        }
        for r in rows
    ]


async def memory_pool(limit: int) -> list[PastDecision]:
    """Le ultime ``limit`` decisioni, materia della memoria del decisore."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT subject_kind, subject_label, hazard_type::text AS hazard, region, decision,"
            " rationale_it, outcome, outcome_note, decided_at"
            " FROM lab_ai_decisions ORDER BY decided_at DESC, id DESC LIMIT $1",
            limit,
        )
    return [
        PastDecision(
            kind=r["subject_kind"],
            label=r["subject_label"],
            hazard=r["hazard"],
            region=r["region"],
            decision=r["decision"],
            rationale_it=r["rationale_it"],
            outcome=r["outcome"],
            outcome_note=r["outcome_note"],
            decided_at=r["decided_at"],
        )
        for r in rows
    ]


async def accepted_today() -> int:
    """Le proposte accettate dal decisore nel giorno UTC di oggi."""
    async with acquire() as conn:
        n: int = await conn.fetchval(
            "SELECT count(*) FROM lab_ai_decisions"
            " WHERE subject_kind = 'planner_proposal' AND decision = 'accept'"
            " AND decided_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
        )
    return n


async def pending_experiments(max_age_days: int) -> list[int]:
    """Gli esperimenti finiti senza decisione, finiti da al più ``max_age_days`` giorni.

    Se chiedono davvero un GO/NO-GO (un gate dichiarato) lo dice il decisore."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT id FROM esperimenti
            WHERE stato = 'finito' AND decisione IS NULL
              AND finito_at >= now() - make_interval(days => $1)
            ORDER BY id
            """,
            max_age_days,
        )
    return [r["id"] for r in rows]


@dataclass(frozen=True, slots=True)
class PendingOutcome:
    id: int
    item: OutcomeInput


async def pending_outcomes() -> list[PendingOutcome]:
    """Le attivazioni e le accettazioni in attesa d'esito, con lo stato di oggi del soggetto."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id, d.subject_kind, d.decision, d.decided_at,
                   v.status AS version_status, v.ended_at AS version_ended_at,
                   (SELECT a.reasons FROM lab_parameter_audit a
                     WHERE a.version_id = v.id AND a.action = 'rollback' AND NOT a.dry_run
                     ORDER BY a.at DESC LIMIT 1) AS rollback_reasons,
                   e.id AS experiment_id, e.decisione AS experiment_decision,
                   e.stato AS experiment_state, e.metriche AS experiment_metrics
            FROM lab_ai_decisions d
            LEFT JOIN lab_parameter_versions v
                   ON d.subject_kind = 'parameter_version' AND v.id = d.subject_id
            LEFT JOIN lab_proposte p
                   ON d.subject_kind = 'planner_proposal' AND p.id = d.subject_id
            LEFT JOIN esperimenti e ON e.id = p.esperimento_id
            WHERE d.outcome = 'pending'
              AND (d.subject_kind, d.decision) IN
                  (('parameter_version', 'activate'), ('planner_proposal', 'accept'))
            ORDER BY d.id
            """
        )
    out: list[PendingOutcome] = []
    for r in rows:
        reasons = _json(r["rollback_reasons"])
        out.append(
            PendingOutcome(
                r["id"],
                OutcomeInput(
                    kind=r["subject_kind"],
                    decision=r["decision"],
                    decided_at=r["decided_at"],
                    version_status=r["version_status"],
                    version_ended_at=r["version_ended_at"],
                    rollback_reasons=[str(x) for x in reasons or []],
                    experiment_decision=r["experiment_decision"],
                    experiment_id=r["experiment_id"],
                    experiment_state=r["experiment_state"],
                    experiment_has_gate=declares_gate(_json(r["experiment_metrics"])),
                ),
            )
        )
    return out


async def set_outcome(decision_id: int, outcome: str, note: str) -> bool:
    """Chiude l'esito di una decisione ancora in attesa."""
    async with acquire() as conn:
        status: str = await conn.execute(
            "UPDATE lab_ai_decisions SET outcome = $2, outcome_at = now(), outcome_note = $3"
            " WHERE id = $1 AND outcome = 'pending'",
            decision_id,
            outcome,
            note,
        )
    return status.endswith(" 1")


async def latest_spend_id(origin: str, since: datetime) -> int | None:
    """La riga di ``spesa_llm`` della chiamata appena fatta da ``origin``."""
    async with acquire() as conn:
        value: int | None = await conn.fetchval(
            "SELECT max(id) FROM spesa_llm WHERE origine = $1 AND registrata_at >= $2",
            origin,
            since,
        )
    return value


__all__ = [
    "PUBLIC_FIELDS",
    "NewDecision",
    "PendingOutcome",
    "accepted_today",
    "latest_spend_id",
    "memory_pool",
    "pending_experiments",
    "pending_outcomes",
    "recent",
    "record",
    "set_outcome",
]
