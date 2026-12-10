"""I limiti tipizzati ricontrollati da `lab_params_activate` nel database (migr. 135)."""

from __future__ import annotations

import json

import asyncpg
import pytest

from limen.core import parameter_promotion as pp
from limen.data.db import acquire
from limen.data.migrate import sync_parameter_limits

pytestmark = pytest.mark.integration

_RULE = {"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.6}


async def _proposta(conn: asyncpg.Connection, sha: str, params: dict[str, object]) -> int:
    vid: int = await conn.fetchval(
        "INSERT INTO lab_parameter_versions (hazard_type, kind, params, params_sha256, gate)"
        " VALUES ('landslide', 'alert_rule', $1::jsonb, $2, '{\"outcome\": \"GO\"}')"
        " RETURNING id",
        json.dumps(params),
        sha,
    )
    await conn.execute(
        "INSERT INTO lab_prospective_evidence (version_id, reference_version_id, hazard_type,"
        " measured_from, measured_to, events, episodes)"
        " VALUES ($1, NULL, 'landslide', now() - interval '7 days', now(), 30, 10)",
        vid,
    )
    return vid


async def _attiva_come_lab(vid: int) -> str:
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        outcome: str = await conn.fetchval(
            "SELECT lab_params_activate($1, NULL, 'test', NULL)", vid
        )
    return outcome


async def _stato_e_audit(vid: int) -> tuple[str, list[tuple[str, list[str]]]]:
    async with acquire() as conn:
        status: str = await conn.fetchval(
            "SELECT status FROM lab_parameter_versions WHERE id = $1", vid
        )
        rows = await conn.fetch(
            "SELECT action, reasons FROM lab_parameter_audit WHERE version_id = $1 ORDER BY id",
            vid,
        )
    return status, [(r["action"], json.loads(r["reasons"])) for r in rows]


async def test_la_sincronizzazione_scrive_i_limiti_dello_yaml(
    reset_db: None, pg_pool: object
) -> None:
    attese = pp.limit_rows(pp.policy())
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT hazard_type::text AS hazard, kind, key, value_type, low, high, choices,"
            " required FROM lab_parameter_limits"
        )
    got = {(r["hazard"], r["kind"], r["key"]): r for r in rows}
    assert set(got) == {(a.hazard, a.kind, a.key) for a in attese}
    for a in attese:
        r = got[(a.hazard, a.kind, a.key)]
        assert r["value_type"] == a.value_type and r["required"] == a.required
        assert (None if r["low"] is None else float(r["low"])) == a.low
        assert (None if r["high"] is None else float(r["high"])) == a.high
        assert (None if r["choices"] is None else tuple(r["choices"])) == a.choices
    # Rigirarla non duplica niente.
    await sync_parameter_limits()
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM lab_parameter_limits") == len(attese)


async def test_il_laboratorio_legge_i_limiti_ma_non_li_scrive(
    reset_db: None, pg_pool: object
) -> None:
    async with acquire() as conn, conn.transaction():
        await conn.execute("SET LOCAL ROLE limen_lab")
        assert await conn.fetchval("SELECT count(*) FROM lab_parameter_limits") > 0
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("UPDATE lab_parameter_limits SET high = 99")


async def test_dentro_i_limiti_si_attiva(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn:
        vid = await _proposta(conn, "a", _RULE)
    assert await _attiva_come_lab(vid) == "activated"
    status, audit = await _stato_e_audit(vid)
    assert status == "active"
    assert [a for a, _ in audit] == ["activate"]


@pytest.mark.parametrize(
    ("params", "atteso"),
    [
        ({**_RULE, "window_days": 9}, "window_days 9 fuori da"),
        ({**_RULE, "window_days": 2.5}, "window_days 2.5 fuori da"),
        ({**_RULE, "decay": 0.95}, "decay 0.95 fuori da"),
        ({**_RULE, "cutoff": 0.01}, "cutoff 0.01 fuori da"),
        ({**_RULE, "decay": "0.5"}, "decay"),
        ({k: v for k, v in _RULE.items() if k != "decay"}, "decay mancante"),
        ({k: v for k, v in _RULE.items() if k != "aggregation"}, "aggregation mancante"),
        ({**_RULE, "aggregation": "max"}, "solo day"),
    ],
)
async def test_fuori_dai_limiti_si_rifiuta_con_la_riga_d_audit(
    reset_db: None, pg_pool: object, params: dict[str, object], atteso: str
) -> None:
    async with acquire() as conn:
        vid = await _proposta(conn, "a", params)
    assert await _attiva_come_lab(vid) == "rejected"
    status, audit = await _stato_e_audit(vid)
    assert status == "rejected"
    assert len(audit) == 1
    action, reasons = audit[0]
    assert action == "reject"
    assert any(atteso in r for r in reasons), reasons


async def test_una_chiave_senza_limite_si_rifiuta(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn:
        vid = await _proposta(conn, "a", {**_RULE, "boost": 1})
    assert await _attiva_come_lab(vid) == "rejected"
    status, audit = await _stato_e_audit(vid)
    assert status == "rejected"
    assert audit[0][0] == "reject"
    assert "chiave boost senza limite" in audit[0][1]


async def test_senza_limiti_allineati_non_si_attiva_niente(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn:
        vid = await _proposta(conn, "a", _RULE)
        await conn.execute("TRUNCATE lab_parameter_limits")
    with pytest.raises(asyncpg.PostgresError, match="nessun limite tipizzato") as rifiuto:
        await _attiva_come_lab(vid)
    assert rifiuto.value.sqlstate == "LP002"
    status, audit = await _stato_e_audit(vid)
    assert status == "proposed"
    assert audit == []


async def test_il_repo_traduce_il_rifiuto_dei_limiti(reset_db: None, pg_pool: object) -> None:
    from limen.data.repos import lab_parameters_repo as repo

    async with acquire() as conn:
        vid = await _proposta(conn, "a", {**_RULE, "window_days": 9})
    version = await repo.by_id(vid)
    assert version is not None
    with pytest.raises(repo.ActivationRejectedError, match="window_days 9 fuori da"):
        await repo.activate(version, expected_active_id=None, actor="test")
    assert (await _stato_e_audit(vid))[0] == "rejected"


async def test_il_laboratorio_vede_se_i_limiti_sono_allineati(
    reset_db: None, pg_pool: object
) -> None:
    from limen.cli import lab_params

    assert await lab_params.limits_aligned()
    async with acquire() as conn:
        await conn.execute("UPDATE lab_parameter_limits SET high = 4 WHERE key = 'window_days'")
    assert not await lab_params.limits_aligned()
