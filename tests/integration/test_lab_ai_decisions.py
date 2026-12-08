"""Le decisioni del decisore AI contro un PostgreSQL vero (migrazione 131)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import asyncpg
import pytest

from limen.data.db import acquire
from limen.data.repos import esperimenti_repo
from limen.data.repos import lab_ai_decisions_repo as repo

pytestmark = pytest.mark.integration


def _decision(subject_id: int = 1, decision: str = "go", **kw: Any) -> repo.NewDecision:
    base = repo.NewDecision(
        subject_kind="experiment",
        subject_id=subject_id,
        subject_label=f"esperimento {subject_id}",
        decision=decision,
        rationale_it="Gate superato, recall sopra il riferimento.",
        actor="ai-decider:chat",
        hazard="landslide",
        region="it-liguria",
        evidence={"recall": 0.9},
        gate_passed=True,
        confidence=0.8,
        model="chat",
    )
    return replace(base, **kw)


async def test_the_same_subject_and_decision_is_recorded_once(
    reset_db: None, pg_pool: object
) -> None:
    first = await repo.record(_decision())
    assert first is not None
    assert await repo.record(_decision()) is None
    assert await repo.record(_decision(decision="no_go")) is not None


async def test_the_public_read_has_only_public_fields(reset_db: None, pg_pool: object) -> None:
    for i in range(3):
        await repo.record(_decision(subject_id=i))
    rows = await repo.recent(2)
    assert len(rows) == 2
    assert tuple(rows[0]) == repo.PUBLIC_FIELDS
    assert rows[0]["subject_id"] == 2
    assert rows[0]["outcome"] == "pending"
    assert isinstance(rows[0]["decided_at"], str)


async def test_checks_refuse_unknown_kinds_and_decisions(reset_db: None, pg_pool: object) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await repo.record(_decision(decision="maybe"))
    with pytest.raises(asyncpg.CheckViolationError):
        await repo.record(_decision(subject_kind="model"))


async def test_an_activated_version_rolled_back_is_pending_until_closed(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        vid = await conn.fetchval(
            "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256, status)"
            " VALUES ('landslide', 'alert_rule', '{}'::jsonb, 's', 'rolled_back') RETURNING id"
        )
        await conn.execute(
            "INSERT INTO lab_parameter_audit (version_id, hazard_type, kind, action, dry_run,"
            " actor, reasons) VALUES ($1, 'landslide', 'alert_rule', 'rollback', false,"
            " 'active-health', '[\"carico 9 %\"]'::jsonb)",
            vid,
        )
    did = await repo.record(
        _decision(subject_kind="parameter_version", subject_id=vid, decision="activate")
    )
    # Un rifiuto non aspetta un esito.
    await repo.record(
        _decision(subject_kind="parameter_version", subject_id=vid, decision="reject")
    )
    pending = await repo.pending_outcomes()
    assert [p.id for p in pending] == [did]
    assert pending[0].item.version_status == "rolled_back"
    assert list(pending[0].item.rollback_reasons) == ["carico 9 %"]
    assert did is not None
    assert await repo.set_outcome(did, "reverted", "rollback: carico 9 %")
    assert not await repo.set_outcome(did, "confirmed", "di nuovo")
    assert await repo.pending_outcomes() == []
    memory = await repo.memory_pool(10)
    assert {(m.decision, m.outcome) for m in memory} == {
        ("activate", "reverted"),
        ("reject", "pending"),
    }


async def test_an_accepted_proposal_carries_its_experiment_decision(
    reset_db: None, pg_pool: object
) -> None:
    eid = await esperimenti_repo.aggiungi(
        esperimenti_repo.Nuova(nome="p", hazard="landslide", comando="backtest", parametri={})
    )
    async with acquire() as conn:
        pid = await conn.fetchval(
            "INSERT INTO lab_proposte (hazard_type, comando, parametri, identita, nome, ipotesi,"
            " prove, spazio_sha256) VALUES ('landslide', 'backtest', '{}'::jsonb, 'i', 'p',"
            " '{}'::jsonb, '{}', 's') RETURNING id"
        )
        await conn.execute(
            "UPDATE lab_proposte SET stato = 'accettata', esperimento_id = $2,"
            " deciso_da = 'ai-decider:chat', deciso_at = now() WHERE id = $1",
            pid,
            eid,
        )
        await conn.execute(
            "UPDATE esperimenti SET stato = 'finito', finito_at = now(), decisione = 'NO-GO',"
            " decisione_at = now() WHERE id = $1",
            eid,
        )
    await repo.record(_decision(subject_kind="planner_proposal", subject_id=pid, decision="accept"))
    assert await repo.accepted_today() == 1
    [p] = await repo.pending_outcomes()
    assert (p.item.experiment_id, p.item.experiment_decision) == (eid, "NO-GO")
    assert (p.item.experiment_state, p.item.experiment_has_gate) == ("finito", False)


async def test_pending_experiments_are_finished_recent_and_undecided(
    reset_db: None, pg_pool: object
) -> None:
    ids = []
    for nome, comando in (("a", "benchmark"), ("b", "benchmark"), ("c", "verifiche-report")):
        ids.append(
            await esperimenti_repo.aggiungi(
                esperimenti_repo.Nuova(nome=nome, hazard="landslide", comando=comando, parametri={})
            )
        )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET stato = 'finito', finito_at = now() WHERE id = ANY($1)", ids
        )
        await conn.execute(
            "UPDATE esperimenti SET decisione = 'GO', decisione_at = now() WHERE id = $1", ids[1]
        )
    # Tutti i comandi: se una misura chiede un GO/NO-GO lo dice il decisore dal gate.
    assert await repo.pending_experiments(60) == [ids[0], ids[2]]


async def test_lab_agents_records_and_closes_but_does_not_rewrite(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab_agents")
        did = await conn.fetchval(
            "INSERT INTO lab_ai_decisions (subject_kind, subject_id, decision, rationale_it, actor)"
            " VALUES ('experiment', 1, 'go', 'x', 'ai-decider:chat') RETURNING id"
        )
        await conn.execute(
            "UPDATE lab_ai_decisions SET outcome = 'confirmed', outcome_at = now() WHERE id = $1",
            did,
        )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(
                "UPDATE lab_ai_decisions SET rationale_it = 'altro' WHERE id = $1", did
            )


async def test_lab_agents_executes_the_activation_function(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn:
        can = await conn.fetchval(
            "SELECT has_function_privilege('limen_lab_agents',"
            " 'public.lab_params_activate(bigint, bigint, text, jsonb)', 'EXECUTE')"
        )
        reads = await conn.fetchval(
            "SELECT has_table_privilege('limen_lab', 'public.lab_ai_decisions', 'SELECT')"
        )
    assert can and reads


async def test_the_lab_runner_records_its_decisions_but_closes_no_outcome(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        did = await conn.fetchval(
            "INSERT INTO lab_ai_decisions (subject_kind, subject_id, decision, rationale_it,"
            " gate_passed, actor) VALUES ('parameter_version', 1, 'hold', 'In attesa.', false,"
            " 'lab-runner:gate') RETURNING id"
        )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(
                "UPDATE lab_ai_decisions SET outcome = 'confirmed' WHERE id = $1", did
            )
