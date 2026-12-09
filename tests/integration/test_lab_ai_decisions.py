"""Le decisioni del decisore AI contro un PostgreSQL vero (migrazione 131)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import asyncpg
import pytest

from limen.data.db import acquire
from limen.data.repos import esperimenti_repo, lab_proposte_repo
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


async def test_holds_repeat_and_do_not_block_a_later_accept(
    reset_db: None, pg_pool: object
) -> None:
    proposal: dict[str, Any] = {"subject_kind": "planner_proposal", "subject_id": 4}
    assert await repo.record(_decision(decision="hold", **proposal)) is not None
    assert await repo.record(_decision(decision="hold", **proposal)) is not None
    assert await repo.record(_decision(decision="accept", **proposal)) is not None
    assert await repo.held_since(1) == {("planner_proposal", 4)}
    # Le attese del runner non sono un raffreddamento del decisore.
    await repo.record(
        _decision(decision="hold", subject_kind="parameter_version", actor="lab-runner:gate")
    )
    assert await repo.held_since(1) == {("planner_proposal", 4)}


async def test_an_action_not_executed_is_hidden_and_frees_the_key(
    reset_db: None, pg_pool: object
) -> None:
    rid = await repo.record(_decision(executed=None))
    assert rid is not None
    assert await repo.recent(10) == []
    await repo.set_executed(rid, False)
    assert await repo.recent(10) == [] and await repo.memory_pool(10) == []
    again = await repo.record(_decision(executed=None))
    assert again is not None
    await repo.set_executed(again, True)
    assert [r["id"] for r in await repo.recent(10)] == [again]


async def test_an_interrupted_round_is_reconciled_from_the_subject(
    reset_db: None, pg_pool: object
) -> None:
    ids = []
    for nome in ("a", "b"):
        ids.append(
            await esperimenti_repo.aggiungi(
                esperimenti_repo.Nuova(
                    nome=nome, hazard="landslide", comando="benchmark", parametri={}
                )
            )
        )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET stato = 'finito', finito_at = now() WHERE id = ANY($1)", ids
        )
        await conn.execute(
            "UPDATE esperimenti SET decisione = 'GO', decisione_at = now() WHERE id = $1", ids[0]
        )
    done = await repo.record(_decision(subject_id=ids[0], executed=None))
    lost = await repo.record(_decision(subject_id=ids[1], executed=None))
    assert await repo.reconcile_interrupted() == 2
    async with acquire() as conn:
        rows = dict(await conn.fetch("SELECT id, executed FROM lab_ai_decisions"))
    assert rows == {done: True, lost: False}


async def test_the_public_read_has_only_public_fields(reset_db: None, pg_pool: object) -> None:
    for i in range(3):
        await repo.record(_decision(subject_id=i))
    rows = await repo.recent(2)
    assert len(rows) == 2
    assert tuple(rows[0]) == repo.PUBLIC_FIELDS
    assert rows[0]["subject_id"] == 2
    assert rows[0]["outcome"] == "pending"
    assert isinstance(rows[0]["decided_at"], str)


@pytest.mark.parametrize(
    ("kind", "decision"),
    [
        ("experiment", "maybe"),
        ("model", "go"),
        ("experiment", "hold"),
        ("experiment", "activate"),
        ("planner_proposal", "go"),
        ("planner_proposal", "rollback"),
        ("parameter_version", "accept"),
    ],
)
async def test_checks_tie_each_kind_to_its_decisions(
    reset_db: None, pg_pool: object, kind: str, decision: str
) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await repo.record(_decision(subject_kind=kind, decision=decision))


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
    assert await repo.set_outcome(did, "reverted", "rollback: carico 9 %", False)
    assert not await repo.set_outcome(did, "confirmed", "di nuovo", True)
    assert await repo.pending_outcomes() == []
    memory = await repo.memory_pool(10)
    assert {(m.decision, m.outcome, m.self_assessed) for m in memory} == {
        ("activate", "reverted", False),
        ("reject", "pending", None),
    }
    assert {m.actor for m in memory} == {"ai-decider:chat"}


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
            ' decisione_at = now(), metriche = \'{"gate": {"outcome": "NO-GO"}}\'::jsonb'
            " WHERE id = $1",
            eid,
        )
    await repo.record(_decision(subject_kind="planner_proposal", subject_id=pid, decision="accept"))
    # Il tetto giornaliero è uno, per il planner e per il decisore.
    assert await lab_proposte_repo.oggi() == (1, 1)
    [p] = await repo.pending_outcomes()
    assert (p.item.experiment_id, p.item.experiment_decision) == (eid, "NO-GO")
    assert (p.item.experiment_state, p.item.experiment_has_gate) == ("finito", True)
    assert p.item.experiment_gate_failed and not p.item.experiment_decided_by_model


async def test_a_later_human_decision_contradicts_the_ai(reset_db: None, pg_pool: object) -> None:
    eid = await esperimenti_repo.aggiungi(
        esperimenti_repo.Nuova(nome="e", hazard="landslide", comando="benchmark", parametri={})
    )
    await repo.record(_decision(subject_id=eid, decision="go"))
    async with acquire() as conn:
        for actor, decisione in (("ai-decider:chat", "NO-GO"), ("operatore", "NO-GO")):
            await conn.execute(
                "INSERT INTO lab_actions (actor, action, target, detail) VALUES"
                " ($1, 'lab_decide', $2, jsonb_build_object('decisione', $3::text, 'code', 0))",
                actor,
                str(eid),
                decisione,
            )
    [p] = await repo.pending_outcomes()
    assert p.item.human_decision == "NO-GO"


async def test_a_human_decision_is_never_overwritten(reset_db: None, pg_pool: object) -> None:
    eid = await esperimenti_repo.aggiungi(
        esperimenti_repo.Nuova(nome="e", hazard="landslide", comando="benchmark", parametri={})
    )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET stato = 'finito', finito_at = now(), decisione = 'NO-GO',"
            " decisione_at = now() WHERE id = $1",
            eid,
        )
    assert not await esperimenti_repo.decidi(eid, "GO", "AI", only_if_undecided=True)
    e = await esperimenti_repo.dettaglio(eid)
    assert e is not None and e.decisione == "NO-GO"
    assert await esperimenti_repo.decidi(eid, "GO", "persona")


async def test_pending_experiments_are_finished_recent_and_undecided(
    reset_db: None, pg_pool: object
) -> None:
    ids = []
    for nome, comando in (("a", "benchmark"), ("b", "benchmark"), ("c", "verifications-report")):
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


async def test_the_planner_comparison_counts_ai_rejects_apart(
    reset_db: None, pg_pool: object
) -> None:
    from limen.data.repos import lab_planner_sessions_repo

    async with acquire() as conn:
        for i, da in enumerate(("operatore", "ai-decider:chat", "ai-decider:gate")):
            await conn.execute(
                "INSERT INTO lab_proposte (hazard_type, comando, parametri, identita, nome,"
                " ipotesi, prove, spazio_sha256, stato, deciso_da, deciso_at)"
                " VALUES ('landslide', 'backtest', '{}'::jsonb, $1, 'p', '{}'::jsonb, '{}', 's',"
                " 'rifiutata', $2, now())",
                f"i{i}",
                da,
            )
    [row] = (await lab_planner_sessions_repo.compare())["by_proposer"]
    assert (row["rejected_by_operator"], row["rejected_by_ai"]) == (1, 2)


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


async def test_the_lab_runner_records_only_through_its_function(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn:
        vid = await conn.fetchval(
            "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256, status)"
            " VALUES ('flood', 'alert_rule', '{}'::jsonb, 's', 'proposed') RETURNING id"
        )
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        did = await conn.fetchval(
            "SELECT lab_ai_decisions_runner($1, 'hold', 'In attesa.', '{}'::jsonb, false)", vid
        )
        row = await conn.fetchrow(
            "SELECT actor, subject_label, executed FROM lab_ai_decisions WHERE id = $1", did
        )
        assert dict(row) == {
            "actor": "lab-runner:gate",
            "subject_label": f"flood alert_rule #{vid}",
            "executed": True,
        }
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(
                "INSERT INTO lab_ai_decisions (subject_kind, subject_id, decision, rationale_it,"
                " actor) VALUES ('parameter_version', 1, 'hold', 'x', 'ai-decider:finto')"
            )
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute(
                "UPDATE lab_ai_decisions SET outcome = 'confirmed' WHERE id = $1", did
            )
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        with pytest.raises(asyncpg.PostgresError, match="non ammessa"):
            await conn.execute(
                "SELECT lab_ai_decisions_runner($1, 'rollback', 'x', '{}'::jsonb, true)", vid
            )
    # Una seconda attivazione della stessa versione non scrive una seconda riga.
    async with acquire() as conn:
        first = await conn.fetchval(
            "SELECT lab_ai_decisions_runner($1, 'activate', 'x', '{}'::jsonb, true)", vid
        )
        second = await conn.fetchval(
            "SELECT lab_ai_decisions_runner($1, 'activate', 'x', '{}'::jsonb, true)", vid
        )
    assert first is not None and second is None


async def test_inconclusive_is_a_decision_of_its_own(reset_db: None, pg_pool: object) -> None:
    """Migrazione 133: il terzo esito si scrive in tutte e due le tabelle (#978)."""
    eid = await esperimenti_repo.aggiungi(
        esperimenti_repo.Nuova(nome="e", hazard="landslide", comando="benchmark", parametri={})
    )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET stato = 'finito', finito_at = now() WHERE id = $1", eid
        )
    assert await repo.record(
        _decision(
            subject_id=eid, decision="inconclusive", gate_passed=False, model=None, executed=None
        )
    )
    assert await esperimenti_repo.decidi(eid, "INCONCLUSIVE", "evidenza insufficiente")
    e = await esperimenti_repo.dettaglio(eid)
    assert e is not None and e.decisione == "INCONCLUSIVE"
    # La riga si chiude come eseguita: la decisione dell'esperimento è la sua.
    assert await repo.reconcile_interrupted() == 1
    async with acquire() as conn:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE esperimenti SET decisione = 'FORSE', decisione_at = now() WHERE id = $1",
                eid,
            )
