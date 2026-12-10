"""Le decisioni del decisore AI del laboratorio e il loro esito (migrazione 131).

Una decisione eseguita per (soggetto, decisione): :func:`record` rieseguito sullo
stesso soggetto non ne scrive una seconda; ``hold`` può ripetersi. Una decisione
con un'azione si scrive prima (``executed`` NULL) e si chiude con
:func:`set_executed` dopo l'azione; :func:`reconcile_interrupted` chiude quelle
rimaste aperte da un giro interrotto, guardando lo stato del soggetto. L'esito
parte ``pending`` e lo chiude :func:`set_outcome`. :func:`recent` è la lettura
pubblica: solo decisioni eseguite, niente dollari, niente prove.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.core.lab_decider import OutcomeInput, PastDecision
from limen.core.lab_review import gate_readings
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
    "hazard_type",
    "region",
    "actor",
    "confidence",
)

_CONFLICT = (
    "ON CONFLICT (subject_kind, subject_id, decision)"
    " WHERE decision <> 'hold' AND executed IS NOT FALSE DO NOTHING"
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
    #: ``None`` = l'azione deve ancora girare (:func:`set_executed` la chiude).
    executed: bool | None = True


async def record(d: NewDecision) -> int | None:
    """La decisione; ``None`` se lo stesso soggetto ha già la stessa decisione eseguita."""
    async with acquire() as conn:
        new_id: int | None = await conn.fetchval(
            f"""
            INSERT INTO lab_ai_decisions
                (subject_kind, subject_id, subject_label, hazard_type, region, decision,
                 rationale_it, evidence, gate_passed, confidence, model, llm_spend_id, actor,
                 executed)
            VALUES ($1, $2, $3, $4::hazard_type, $5, $6, $7, $8::jsonb, $9, $10, $11, $12, $13,
                    $14)
            {_CONFLICT}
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
            d.executed,
        )
    return new_id


async def set_executed(decision_id: int, executed: bool) -> None:
    """Chiude una decisione scritta prima della sua azione."""
    async with acquire() as conn:
        await conn.execute(
            "UPDATE lab_ai_decisions SET executed = $2 WHERE id = $1 AND executed IS NULL",
            decision_id,
            executed,
        )


async def reconcile_interrupted() -> int:
    """Chiude le decisioni rimaste aperte (``executed`` NULL) da un giro interrotto.

    Eseguita se il soggetto è nello stato che la decisione voleva, se no non
    eseguita. Il decisore gira a una replica: all'inizio di un giro nessuna
    azione è in corso."""
    async with acquire() as conn:
        status: str = await conn.execute(
            """
            UPDATE lab_ai_decisions d SET executed = coalesce(CASE d.subject_kind
                WHEN 'planner_proposal' THEN (
                    SELECT p.stato = CASE d.decision WHEN 'accept' THEN 'accettata'
                                                     ELSE 'rifiutata' END
                    FROM lab_proposte p WHERE p.id = d.subject_id)
                WHEN 'experiment' THEN (
                    SELECT e.decisione = upper(replace(d.decision, '_', '-'))
                    FROM esperimenti e WHERE e.id = d.subject_id)
                WHEN 'parameter_version' THEN (
                    SELECT CASE d.decision WHEN 'activate'
                                THEN v.status IN ('active', 'retired', 'rolled_back')
                                ELSE v.status = 'rejected' END
                    FROM lab_parameter_versions v WHERE v.id = d.subject_id)
                END, false)
            WHERE d.executed IS NULL
            """
        )
    return int(status.split()[-1])


async def recent(limit: int = 50, *, evidence: bool = False) -> list[dict[str, Any]]:
    """Le ultime decisioni eseguite, dalla più recente, con i soli campi pubblici.

    Con ``evidence`` ogni riga porta anche le prove grezze, per chi ne estrae
    una proiezione pubblica (``core.lab_today``): non vanno mostrate così."""
    columns = [f"{k}::text AS {k}" if k == "hazard_type" else k for k in PUBLIC_FIELDS]
    if evidence:
        columns.append("evidence")
    async with acquire() as conn:
        rows = await conn.fetch(
            f"SELECT {', '.join(columns)} FROM lab_ai_decisions WHERE executed"
            " ORDER BY decided_at DESC, id DESC LIMIT $1",
            limit,
        )
    out: list[dict[str, Any]] = []
    for r in rows:
        d = {
            k: (r[k].isoformat() if k in ("decided_at", "outcome_at") and r[k] else r[k])
            for k in PUBLIC_FIELDS
        }
        if evidence:
            d["evidence"] = _json(r["evidence"]) or {}
        out.append(d)
    return out


async def proposal_decisions(since: datetime | None = None) -> dict[tuple[str, str], int]:
    """Le decisioni eseguite sulle proposte del planner, per (proponente, decisione) (#870).

    Il proponente è ``baseline`` o ``model``, come in ``lab_planner_sessions_repo.compare``."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT CASE WHEN p.modello = 'baseline' THEN 'baseline' ELSE 'model' END AS proposer,
                   d.decision, count(*)::int AS n
            FROM lab_ai_decisions d
            JOIN lab_proposte p ON p.id = d.subject_id
            WHERE d.subject_kind = 'planner_proposal' AND d.executed
              AND ($1::timestamptz IS NULL OR d.decided_at >= $1)
            GROUP BY 1, 2
            """,
            since,
        )
    return {(str(r["proposer"]), str(r["decision"])): int(r["n"]) for r in rows}


async def memory_pool(limit: int) -> list[PastDecision]:
    """Le ultime ``limit`` decisioni eseguite, materia della memoria del decisore."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT subject_kind, subject_label, hazard_type::text AS hazard, region, decision,"
            " rationale_it, outcome, outcome_note, decided_at, actor, gate_passed,"
            " outcome_self_assessed"
            " FROM lab_ai_decisions WHERE executed ORDER BY decided_at DESC, id DESC LIMIT $1",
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
            actor=r["actor"],
            gate_passed=r["gate_passed"],
            self_assessed=r["outcome_self_assessed"],
        )
        for r in rows
    ]


async def held_since(hours: int) -> set[tuple[str, int]]:
    """I soggetti che il decisore ha messo in attesa nelle ultime ``hours`` ore."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT DISTINCT subject_kind, subject_id FROM lab_ai_decisions"
            " WHERE decision = 'hold' AND actor LIKE 'ai-decider:%' AND executed"
            " AND decided_at >= now() - make_interval(hours => $1)",
            hours,
        )
    return {(r["subject_kind"], r["subject_id"]) for r in rows}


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
    """Le decisioni eseguite in attesa d'esito, con lo stato di oggi del soggetto.

    Attivazioni di versioni, proposte accettate (con la loro corsa) e GO/NO-GO
    del decisore (con l'eventuale decisione diversa di una persona, da
    ``lab_actions``)."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT d.id, d.subject_kind, d.decision, d.decided_at,
                   v.status AS version_status, v.ended_at AS version_ended_at,
                   (SELECT a.reasons FROM lab_parameter_audit a
                     WHERE a.version_id = v.id AND a.action = 'rollback' AND NOT a.dry_run
                     ORDER BY a.at DESC LIMIT 1) AS rollback_reasons,
                   e.id AS experiment_id, e.decisione AS experiment_decision,
                   e.stato AS experiment_state, e.metriche AS experiment_metrics,
                   EXISTS (SELECT 1 FROM lab_ai_decisions x
                            WHERE x.subject_kind = 'experiment' AND x.subject_id = e.id
                              AND x.executed AND x.model IS NOT NULL
                              AND x.decision = lower(replace(e.decisione, '-', '_')))
                       AS experiment_decided_by_model,
                   (SELECT a.detail ->> 'decisione' FROM lab_actions a
                     WHERE d.subject_kind = 'experiment' AND a.action = 'lab_decide'
                       AND a.target = d.subject_id::text AND a.at > d.decided_at
                       AND a.actor NOT LIKE 'ai-decider:%'
                       AND a.detail ->> 'code' = '0'
                       AND a.detail ->> 'decisione' IS DISTINCT FROM
                           upper(replace(d.decision, '_', '-'))
                     ORDER BY a.at DESC LIMIT 1) AS human_decision
            FROM lab_ai_decisions d
            LEFT JOIN lab_parameter_versions v
                   ON d.subject_kind = 'parameter_version' AND v.id = d.subject_id
            LEFT JOIN lab_proposte p
                   ON d.subject_kind = 'planner_proposal' AND p.id = d.subject_id
            LEFT JOIN esperimenti e ON e.id = p.esperimento_id
            WHERE d.outcome = 'pending' AND d.executed
              AND (d.subject_kind, d.decision) IN
                  (('parameter_version', 'activate'), ('planner_proposal', 'accept'),
                   ('experiment', 'go'), ('experiment', 'no_go'),
                   ('experiment', 'inconclusive'))
            ORDER BY d.id
            """
        )
    out: list[PendingOutcome] = []
    for r in rows:
        readings = gate_readings(_json(r["experiment_metrics"]))
        out.append(
            PendingOutcome(
                r["id"],
                OutcomeInput(
                    kind=r["subject_kind"],
                    decision=r["decision"],
                    decided_at=r["decided_at"],
                    version_status=r["version_status"],
                    version_ended_at=r["version_ended_at"],
                    rollback_reasons=[str(x) for x in _json(r["rollback_reasons"]) or []],
                    experiment_decision=r["experiment_decision"],
                    experiment_id=r["experiment_id"],
                    experiment_state=r["experiment_state"],
                    experiment_has_gate=bool(readings),
                    experiment_gate_failed="no_go" in readings,
                    experiment_decided_by_model=bool(r["experiment_decided_by_model"]),
                    human_decision=r["human_decision"],
                ),
            )
        )
    return out


async def set_outcome(decision_id: int, outcome: str, note: str, self_assessed: bool) -> bool:
    """Chiude l'esito di una decisione ancora in attesa."""
    async with acquire() as conn:
        status: str = await conn.execute(
            "UPDATE lab_ai_decisions SET outcome = $2, outcome_at = now(), outcome_note = $3,"
            " outcome_self_assessed = $4 WHERE id = $1 AND outcome = 'pending'",
            decision_id,
            outcome,
            note,
            self_assessed,
        )
    return status.endswith(" 1")


async def latest_spend(origin: str, since: datetime) -> tuple[int, str] | None:
    """(id, modello che ha risposto) della riga di ``spesa_llm`` appena scritta da ``origin``."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            "SELECT id, modello FROM spesa_llm WHERE origine = $1 AND registrata_at >= $2"
            " ORDER BY id DESC LIMIT 1",
            origin,
            since,
        )
    return None if r is None else (int(r["id"]), str(r["modello"]))


async def record_runner(
    version_id: int,
    decision: str,
    rationale: str,
    evidence: Mapping[str, Any],
    gate_passed: bool,
) -> int | None:
    """Una decisione del runner, da ``lab_ai_decisions_runner`` (attore ``lab-runner:gate``)."""
    async with acquire() as conn:
        new_id: int | None = await conn.fetchval(
            "SELECT lab_ai_decisions_runner($1, $2, $3, $4::jsonb, $5)",
            version_id,
            decision,
            rationale,
            json.dumps(dict(evidence), ensure_ascii=False, default=str),
            gate_passed,
        )
    return new_id


__all__ = [
    "PUBLIC_FIELDS",
    "NewDecision",
    "PendingOutcome",
    "held_since",
    "latest_spend",
    "memory_pool",
    "pending_experiments",
    "pending_outcomes",
    "proposal_decisions",
    "recent",
    "reconcile_interrupted",
    "record",
    "record_runner",
    "set_executed",
    "set_outcome",
]
