"""La conferma della regola attiva contro un Postgres vero (#884): rollback e audit."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest

from limen.cli import active_health as cmd
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo
from limen.data.repos import lab_parameters_repo as params_repo

pytestmark = pytest.mark.integration

H = HazardType.LANDSLIDE
A = "999401"
B = "999402"
LOUD = {"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.36}
CALM = {"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.9}
START = date(2031, 3, 1)
END = START + timedelta(days=12)


async def _clean(conn: Any) -> None:
    await conn.execute(
        "DELETE FROM comune_alerts WHERE hazard_type = 'landslide' AND day >= $1 AND day < $2",
        START,
        END,
    )
    await conn.execute(
        "DELETE FROM lab_parameter_audit WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )
    await conn.execute(
        "UPDATE comune_alerts SET params_version_id = NULL WHERE params_version_id IN"
        " (SELECT id FROM lab_parameter_versions WHERE hazard_type = 'landslide'"
        " AND kind = 'alert_rule')"
    )
    await conn.execute("DELETE FROM lab_prospective_evidence")
    # Il rifiuto (130) scrive anche lui l'audit, che tiene la versione.
    await conn.execute(
        "DELETE FROM lab_parameter_audit WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )
    await conn.execute(
        "DELETE FROM lab_parameter_versions WHERE hazard_type = 'landslide' AND kind = 'alert_rule'"
    )


@pytest.fixture
async def clean(pg_pool: Any) -> AsyncIterator[None]:
    async with acquire() as conn:
        await conn.execute(
            "SELECT ensure_partitions('comune_alerts', $1::date, $2::date)", START, END
        )
        await _clean(conn)
    try:
        yield
    finally:
        async with acquire() as conn:
            await _clean(conn)


async def _evidence(version_id: int, reference_id: int | None) -> None:
    """La prova prospettica che `lab_params_activate` (129) chiede prima di attivare."""
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO lab_prospective_evidence (version_id, reference_version_id,"
            " hazard_type, measured_from, measured_to, events, episodes)"
            " VALUES ($1, $2, 'landslide', now() - interval '7 days', now(), 30, 10)",
            version_id,
            reference_id,
        )


async def _activate_two() -> tuple[int, int]:
    go = {"outcome": "GO"}
    previous = await params_repo.propose(
        "landslide", "alert_rule", CALM, source_experiment_id=None, gate=go, actor="test"
    )
    await _evidence(previous.id, None)
    await params_repo.activate(previous, expected_active_id=None, actor="test")
    current = await params_repo.propose(
        "landslide", "alert_rule", LOUD, source_experiment_id=None, gate=go, actor="test"
    )
    await _evidence(current.id, previous.id)
    await params_repo.activate(current, expected_active_id=previous.id, actor="test")
    activated = datetime.combine(
        START - timedelta(days=1), time(12), tzinfo=comune_alerts_repo.ROME
    )
    async with acquire() as conn:
        await conn.execute(
            "UPDATE lab_parameter_versions SET activated_at = $2 WHERE id = $1",
            current.id,
            activated,
        )
    return previous.id, current.id


async def _rows(version_id: int, other_id: int) -> None:
    """Le prime cinque giornate le scrive l'attiva, le altre una versione diversa."""
    rows: list[tuple[str, date, float | None, bool | None, int]] = []
    for k in range(10):
        d = START + timedelta(days=k)
        vid = version_id if k < 5 else other_id
        rows.append((A, d, 0.4, True, vid))
        rows.append((B, d, None, None, vid))
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, params_version_id) VALUES ($1, 'landslide', $2, 0, $3, 0.36, $4, $5)",
            rows,
        )


async def _loud_rows(version_id: int, days: int) -> None:
    """Valori grezzi 0,4 su due comuni: la LOUD (soglia 0,36) li accende, la CALM (0,9) no."""
    rows = [
        (c, START + timedelta(days=k), 0.4, True, version_id) for k in range(days) for c in (A, B)
    ]
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, params_version_id) VALUES ($1, 'landslide', $2, 0, $3, 0.36, $4, $5)",
            rows,
        )


async def test_version_states_ignores_other_versions_and_keeps_unmeasured(clean: None) -> None:
    previous_id, current_id = await _activate_two()
    await _rows(current_id, previous_id)
    states = await comune_alerts_repo.version_states(H, current_id, START, END)
    assert sorted(states[A]) == [START + timedelta(days=k) for k in range(5)]
    assert all(a is True for a in states[A].values())
    # Non misurato resta None, non diventa «calmo».
    assert all(a is None for a in states[B].values())


async def test_load_over_cap_rolls_back_with_audit(
    clean: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous_id, current_id = await _activate_two()
    # Dieci giorni misurati dopo l'attivazione: carico 100 % contro 0 % della precedente.
    await _loud_rows(current_id, 10)
    monkeypatch.setattr(comune_alerts_repo, "rome_today", lambda: START + timedelta(days=10))

    reasons, info = await cmd.check_active(H, truth_filters=TruthFilters())

    assert info["health"]["days"] == 10 and info["health"]["previous_load"] == 0.0
    assert len(reasons) == 1 and "carico" in reasons[0]
    assert info["restored"] == previous_id
    active = await params_repo.active("landslide", "alert_rule")
    assert active is not None and active.id == previous_id
    # La finestra di conferma della ripristinata riparte da adesso (R22).
    assert active.activated_at is not None
    # R22: l'attivazione ripristinata riparte adesso (orologio del DB), non dalla vecchia data.
    assert abs((active.activated_at - datetime.now(UTC)).total_seconds()) < 120
    [entry] = [
        a
        for a in await params_repo.audit()
        if a["action"] == "rollback" and a["version_id"] == current_id
    ]
    assert entry["actor"] == "lab:active-health" and not entry["dry_run"]
    assert "carico" in entry["reasons"][0]

    # La seconda corsa non ha giorni conclusi della ripristinata: niente da togliere.
    reasons, _ = await cmd.check_active(H, truth_filters=TruthFilters())
    assert reasons == []
    again = await params_repo.active("landslide", "alert_rule")
    assert again is not None and again.id == previous_id


async def test_under_min_days_is_under_observation(
    clean: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, current_id = await _activate_two()
    await _loud_rows(current_id, 3)
    monkeypatch.setattr(comune_alerts_repo, "rome_today", lambda: START + timedelta(days=10))

    reasons, info = await cmd.check_active(H, truth_filters=TruthFilters())

    assert reasons == [] and info["health"]["days"] == 3
    assert info["health"]["load"] == 1.0
    assert "In osservazione" in cmd.report_body(H, info)
    active = await params_repo.active("landslide", "alert_rule")
    assert active is not None and active.id == current_id


async def test_without_active_version_nothing_happens(clean: None) -> None:
    reasons, info = await cmd.check_active(H, truth_filters=TruthFilters())
    assert reasons == [] and info["active"] is None
