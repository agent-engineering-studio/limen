"""La prova prospettica in ombra contro un Postgres vero (#876, migrazione 126)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest

from limen.cli import lab_params
from limen.cli import prospective_shadow as cmd
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo, lab_prospective_repo
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_parameters_repo as params_repo

pytestmark = pytest.mark.integration

H = HazardType.LANDSLIDE
A = "999301"
B = "999302"
# 0,36: sopra il Moderato delle frane (0,35), il pavimento del cutoff (R29).
PARAMS = {"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.36}


async def _clean(conn: Any, start: date, end: date) -> None:
    # La serie si legge su tutti i comuni: i giorni misurati qui devono essere solo nostri.
    await conn.execute(
        "DELETE FROM comune_alerts WHERE hazard_type = 'landslide' AND day >= $1 AND day < $2",
        start,
        end,
    )
    await conn.execute("DELETE FROM lab_prospective_evidence")
    await conn.execute(
        "DELETE FROM lab_parameter_audit WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )
    await conn.execute(
        "UPDATE comune_alerts SET params_version_id = NULL WHERE params_version_id IN"
        " (SELECT id FROM lab_parameter_versions WHERE hazard_type = 'landslide'"
        " AND kind = 'alert_rule')"
    )
    # Il rifiuto (130) scrive anche lui l'audit, che tiene la versione.
    await conn.execute(
        "DELETE FROM lab_parameter_audit WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )
    await conn.execute(
        "DELETE FROM lab_parameter_versions WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )


@pytest.fixture
async def sealed(pg_pool: Any) -> AsyncIterator[date]:
    """Il primo giorno del periodo sigillato frane aperto (migrazione 109)."""
    async with acquire() as conn:
        starts_on: date = await conn.fetchval(
            "SELECT min(starts_on) FROM lab_holdouts"
            " WHERE hazard_type = 'landslide' AND spent_at IS NULL"
        )
        start, end = starts_on - timedelta(days=10), starts_on + timedelta(days=12)
        await conn.execute(
            "SELECT ensure_partitions('comune_alerts', $1::date, $2::date)", start, end
        )
        await _clean(conn, start, end)
    try:
        yield starts_on
    finally:
        async with acquire() as conn:
            await _clean(conn, start, end)


async def _rows(s: date) -> None:
    rows: list[tuple[str, date, int, float | None]] = []
    for k in range(10):
        d = s + timedelta(days=k)
        rows.append((A, d, 0, 0.4 if k == 2 else (None if k == 3 else 0.1)))
        rows.append((B, d, 0, 0.1))
    # La previsione non è la serie osservata.
    rows.append((B, s + timedelta(days=1), 24, 0.99))
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value,"
            " cutoff, alert) VALUES ($1, 'landslide', $2, $3, $4::float8, 0.35,"
            " $4::float8 >= 0.35::float8)",
            rows,
        )


async def _proposal(created_at: datetime) -> params_repo.ParameterVersion:
    v = await params_repo.propose(
        "landslide",
        "alert_rule",
        PARAMS,
        source_experiment_id=None,
        gate={"outcome": "GO"},
        actor="test",
    )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE lab_parameter_versions SET created_at = $2 WHERE id = $1", v.id, created_at
        )
    [found] = [x for x in await params_repo.proposed("landslide", "alert_rule") if x.id == v.id]
    return found


async def test_day_series_is_the_raw_observed_value(sealed: date) -> None:
    await _rows(sealed)
    series = await comune_alerts_repo.day_series(H, sealed, sealed + timedelta(days=10))
    assert set(series) == {A, B}
    assert series[A][sealed + timedelta(days=2)] == pytest.approx(0.4)
    assert series[A][sealed + timedelta(days=3)] is None
    assert series[B][sealed + timedelta(days=1)] == pytest.approx(0.1)


async def test_command_writes_evidence_and_decide_holds(
    sealed: date, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _rows(sealed)
    v = await _proposal(datetime.combine(sealed - timedelta(days=1), time(12), tzinfo=cmd.ps.ROME))
    monkeypatch.setenv("LIMEN_PROSPECTIVE_HAZARD", "landslide")
    monkeypatch.setenv("LIMEN_TRUTH_INDEPENDENT_ONLY", "")
    monkeypatch.setenv("LIMEN_TRUTH_MIN_QUALITY", "")
    monkeypatch.setattr(cmd, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(cmd.comune_alerts_repo, "rome_today", lambda: sealed + timedelta(days=10))

    assert await cmd.run() == 0

    async with acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM lab_prospective_evidence WHERE version_id = $1", v.id
        )
    assert row is not None
    assert row["measured_from"] == datetime.combine(sealed, time.min, tzinfo=cmd.ps.ROME)
    assert row["reference_version_id"] is None
    # 20 comuni-giorno, uno non misurato; la sola allerta è A il terzo giorno.
    assert row["load"] == pytest.approx(1 / 19)
    # Il riferimento (base 0,35) accende lo stesso comune-giorno.
    assert row["reference_load"] == pytest.approx(1 / 19)

    ev = await lab_prospective_repo.latest(v.id, None)
    assert ev is not None and ev.load == pytest.approx(1 / 19)
    # Misurata contro un altro riferimento: non vale.
    assert await lab_prospective_repo.latest(v.id, 999_999) is None

    experiment = repo.Esperimento(
        id=1,
        nome="p",
        descrizione="",
        hazard_type="landslide",
        comando="prospective-shadow",
        parametri={},
        argomenti=[],
        issue=None,
        stato="finito",
        priorita=0,
        creato_at=datetime.now(cmd.ps.ROME),
        iniziato_at=None,
        finito_at=None,
        avanzamento=None,
        metriche={"hazard": "landslide", "versions": [v.id]},
        provenienza=None,
        errore=None,
        decisione=None,
        decisione_nota=None,
        decisione_at=None,
    )
    await lab_params._consider_prospective(experiment, apply_switch=True)
    audit = [a for a in await params_repo.audit() if a["version_id"] == v.id]
    # Pochi eventi giudicabili: la proposta resta in attesa, niente si attiva.
    assert audit[0]["action"] == "hold"
    assert (await params_repo.active("landslide", "alert_rule")) is None
