"""Registro dei parametri del laboratorio contro un PostgreSQL vero (#880, migr. 111)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import asyncpg
import pytest

from limen.core.parameter_promotion import Decision
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_parameters_repo as reg

pytestmark = pytest.mark.integration

RULE = {"aggregation": "day", "window_days": 2, "decay": 0.5}


async def _esperimento(nome: str) -> int:
    return await repo.aggiungi(
        repo.Nuova(
            nome=nome,
            hazard="landslide",
            comando="tune-alert-rule",
            parametri={"LIMEN_TUNE_SERIES": nome},
        )
    )


async def _proposta(nome: str, params: dict[str, object] = RULE) -> reg.ParameterVersion:
    eid = await _esperimento(nome)
    return await reg.propose(
        "landslide",
        "alert_rule",
        params,
        source_experiment_id=eid,
        gate={"outcome": "GO"},
        actor="lab",
    )


async def _prova(v: reg.ParameterVersion, contro: int | None) -> None:
    """Una prova prospettica contro l'attiva ``contro``: la funzione 129 la richiede."""
    from limen.data.db import acquire

    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO lab_prospective_evidence (version_id, reference_version_id,"
            " hazard_type, measured_from, measured_to, events, episodes)"
            " VALUES ($1, $2, 'landslide', now() - interval '7 days', now(), 30, 10)",
            v.id,
            contro,
        )


async def test_la_proposta_e_idempotente_per_esperimento(reset_db: None, pg_pool: object) -> None:
    v = await _proposta("a")
    again = await reg.propose(
        "landslide",
        "alert_rule",
        RULE,
        source_experiment_id=v.source_experiment_id,
        gate=None,
        actor="lab",
    )
    assert again.id == v.id
    assert [a["action"] for a in await reg.audit()] == ["propose"]


async def test_la_proposta_senza_esperimento_e_idempotente(reset_db: None, pg_pool: object) -> None:
    a = await reg.propose(
        "flood", "alert_rule", RULE, source_experiment_id=None, gate=None, actor="operatore"
    )
    b = await reg.propose(
        "flood", "alert_rule", RULE, source_experiment_id=None, gate=None, actor="operatore"
    )
    assert a.id == b.id
    assert len(await reg.versions()) == 1


async def test_attivazione_compare_and_swap_e_rollback(reset_db: None, pg_pool: object) -> None:
    v1 = await _proposta("a")
    await _prova(v1, None)
    await reg.activate(v1, expected_active_id=None, actor="lab")
    v2 = await _proposta("b", {**RULE, "window_days": 3})
    await _prova(v2, v1.id)
    with pytest.raises(reg.ActiveVersionChangedError):
        await reg.activate(v2, expected_active_id=None, actor="lab")
    assert (await reg.active("landslide", "alert_rule")).id == v1.id  # type: ignore[union-attr]
    await reg.activate(v2, expected_active_id=v1.id, actor="lab")
    attiva = await reg.active("landslide", "alert_rule")
    assert attiva is not None and attiva.id == v2.id and attiva.previous_id == v1.id

    restored = await reg.rollback("landslide", "alert_rule", reasons=["prova"], actor="operatore")
    assert restored == v1.id
    stati = {v.id: v.status for v in await reg.versions()}
    assert stati == {v1.id: "active", v2.id: "rolled_back"}
    assert await reg.rollback("landslide", "alert_rule", reasons=["x"], actor="o") is None
    assert await reg.active("landslide", "alert_rule") is None
    assert await reg.rollback("landslide", "alert_rule", reasons=["x"], actor="o") is None
    assert await reg.last_change_at("landslide", "alert_rule") is not None


async def test_due_attivazioni_concorrenti_una_sola_vince(reset_db: None, pg_pool: object) -> None:
    a = await _proposta("a")
    b = await _proposta("b", {**RULE, "window_days": 4})
    await _prova(a, None)
    await _prova(b, None)
    esiti = await asyncio.gather(
        reg.activate(a, expected_active_id=None, actor="lab"),
        reg.activate(b, expected_active_id=None, actor="lab"),
        return_exceptions=True,
    )
    assert sum(e is None for e in esiti) == 1
    assert sum(isinstance(e, reg.ActiveVersionChangedError) for e in esiti) == 1
    assert len([v for v in await reg.versions() if v.status == "active"]) == 1


async def test_l_indice_impedisce_due_attive_anche_a_mano(reset_db: None, pg_pool: object) -> None:
    from limen.data.db import acquire

    a = await _proposta("a")
    b = await _proposta("b", {**RULE, "window_days": 4})
    await _prova(a, None)
    await reg.activate(a, expected_active_id=None, actor="lab")
    async with acquire() as conn:
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "UPDATE lab_parameter_versions SET status = 'active' WHERE id = $1", b.id
            )


async def test_senza_gate_go_o_senza_prova_il_database_rifiuta(
    reset_db: None, pg_pool: object
) -> None:
    """La funzione 129 ricontrolla i requisiti: un rifiuto non lascia scritture."""
    senza_prova = await _proposta("a")
    with pytest.raises(reg.ActivationRefusedError, match="prova prospettica"):
        await reg.activate(senza_prova, expected_active_id=None, actor="lab")
    senza_go = await reg.propose(
        "landslide",
        "alert_rule",
        {**RULE, "window_days": 4},
        source_experiment_id=None,
        gate={"outcome": "INDETERMINATE"},
        actor="lab",
    )
    await _prova(senza_go, None)
    with pytest.raises(reg.ActivationRefusedError, match="gate GO"):
        await reg.activate(senza_go, expected_active_id=None, actor="lab")
    assert await reg.active("landslide", "alert_rule") is None
    assert {v.status for v in await reg.versions()} == {"proposed"}
    assert [a["action"] for a in await reg.audit()] == ["propose", "propose"]


async def test_un_rifiuto_in_prova_chiude_la_proposta_e_resta_nell_audit(
    reset_db: None, pg_pool: object
) -> None:
    v = await _proposta("a")
    await reg.record(v, Decision("hold", ("prospective",), True), actor="lab")
    await reg.record(v, Decision("reject", ("gate",), True), actor="lab")
    [versione] = await reg.versions()
    assert versione.status == "rejected"
    azioni = [(a["action"], a["dry_run"]) for a in await reg.audit()]
    assert azioni == [("reject", True), ("hold", True), ("propose", False)]
    assert await reg.last_change_at("landslide", "alert_rule") is None
    assert datetime.now(UTC) >= versione.created_at


async def test_il_database_rifiuta_un_aggregazione_non_servita(
    reset_db: None, pg_pool: object
) -> None:
    """R36: la funzione attiva una `alert_rule` solo con l'aggregazione `day`,
    anche se il controllo in Python è stato saltato; dalla 135 la chiude con il suo audit."""
    v = await _proposta("a", {**RULE, "aggregation": "max"})
    await _prova(v, None)
    with pytest.raises(reg.ActivationRejectedError):
        await reg.activate(v, expected_active_id=None, actor="lab")
    assert await reg.active("landslide", "alert_rule") is None
    [rifiuto, _] = await reg.audit()
    assert rifiuto["action"] == "reject"
    assert any("solo day" in r for r in rifiuto["reasons"])


async def test_il_rifiuto_scrive_attore_motivi_e_controlli(reset_db: None, pg_pool: object) -> None:
    v = await _proposta("a")
    await reg.record(v, Decision("reject", ("carico",), False, {"load": False}), actor="operatore")
    [riga] = [a for a in await reg.audit() if a["action"] == "reject"]
    assert riga["actor"] == "operatore" and riga["dry_run"] is False
    assert "carico" in str(riga["reasons"]) and "load" in str(riga["checks"])
