"""Le campagne a più fedeltà contro un PostgreSQL vero (#876)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from limen.cli import lab_campaign
from limen.data.db import acquire
from limen.data.repos import lab_campaigns_repo as repo

pytestmark = pytest.mark.integration

TODAY = date(2026, 12, 20)
#: La recall vera di ogni candidato: 0.2 il migliore, poi a scendere.
QUALITY = {"0.1": 0.30, "0.15": 0.40, "0.2": 0.60, "0.25": 0.50, "0.3": 0.35}


async def _queued(campaign_id: int) -> list[tuple[int, str, str, str]]:
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT e.id, r.candidate, r.fidelity, r.subset
            FROM lab_campaign_runs r JOIN esperimenti e ON e.id = r.experiment_id
            WHERE r.campaign_id = $1 AND e.stato = 'in_coda'
            ORDER BY e.id
            """,
            campaign_id,
        )
    return [(r["id"], r["candidate"], r["fidelity"], r["subset"]) for r in rows]


async def _finish(
    experiment_id: int, candidate: str, *, hours: float = 1.0, failed: bool = False
) -> None:
    metrics = {
        "per_comune": {
            "colti_carico": round(QUALITY.get(candidate, 0.1) * 100),
            "eventi": 100,
            "soglia_carico": 0.5,
        }
    }
    async with acquire() as conn:
        await conn.execute(
            """
            UPDATE esperimenti
            SET stato = $2, iniziato_at = now() - make_interval(secs => $3),
                finito_at = now(), metriche = $4::jsonb
            WHERE id = $1
            """,
            experiment_id,
            "fallito" if failed else "finito",
            hours * 3600,
            None if failed else json.dumps(metrics),
        )


async def _drain(campaign_id: int, **finish: object) -> None:
    for _ in range(10):
        queued = await _queued(campaign_id)
        if not queued:
            return
        for eid, cand, _f, _s in queued:
            await _finish(eid, cand)
        await lab_campaign.advance(campaign_id, today=TODAY)


@pytest.fixture()
def five_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cinque candidati invece di nove: lo stesso percorso, meno righe."""
    from limen.core import lab_campaign as lc

    real = lc.candidates
    monkeypatch.setattr(
        lab_campaign.lc,
        "candidates",
        lambda c: {k: v for k, v in real(c).items() if k in QUALITY},
    )


async def test_halving_queues_rung_by_rung_and_selects_the_best(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    first = await _queued(cid)
    assert len(first) == 5
    assert {f for _e, _c, f, _s in first} == {"screening"}
    assert all(s.startswith("it-liguria:") for _e, _c, _f, s in first)
    async with acquire() as conn:
        nomi = [r["nome"] for r in await conn.fetch("SELECT nome FROM esperimenti ORDER BY id")]
        params = await conn.fetchval("SELECT parametri FROM esperimenti WHERE id = $1", first[0][0])
    assert nomi[0].startswith(f"campagna {cid} · halving · screening · BACKTEST_RAIN_NODE_DEG=")
    assert json.loads(params)["LIMEN_BACKTEST_AOI"] == "it-liguria"

    for eid, cand, _f, _s in first:
        await _finish(eid, cand, hours=2.0)
    await lab_campaign.advance(cid, today=TODAY)
    second = await _queued(cid)
    # Un solo candidato sale (5 // 3): la Liguria è riusata, il Piemonte è nuovo.
    assert [(c, f) for _e, c, f, _s in second] == [("0.2", "regions")]
    assert second[0][3].startswith("it-piemonte:")
    async with acquire() as conn:
        reused = await conn.fetchval(
            "SELECT count(*) FROM lab_campaign_runs WHERE campaign_id = $1 AND reused", cid
        )
    assert reused == 1

    await _drain(cid)
    row = await repo.get(cid)
    assert row is not None
    assert row.status == "done" and row.selected == "0.2" and row.selected_on == "calibration"
    # cinque corse da 2 h di screening, poi le corse da 1 h: la Liguria riusata si paga
    # di nuovo nel budget della politica (il costo di misura, non del laboratorio).
    assert row.spent_hours == pytest.approx(10 + 2 + 1 + 2 + 1 + 1)


async def test_a_failed_run_fails_its_candidate_and_the_campaign_goes_on(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    for eid, cand, _f, _s in await _queued(cid):
        await _finish(eid, cand, failed=cand == "0.2")
    await lab_campaign.advance(cid, today=TODAY)
    assert [c for _e, c, _f, _s in await _queued(cid)] == ["0.25"]
    await _drain(cid)
    row = await repo.get(cid)
    assert row is not None and row.selected == "0.25"
    sh_stops = row.state["measurements"]
    failed = [m for m in sh_stops if m["candidate"] == "0.2"]
    assert failed and failed[0]["values"] is None and "fallito" in failed[0]["reason"]


async def test_random_spends_the_budget_on_the_full_rung(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    cid = await lab_campaign.start("landslide", "random", actor="test")
    queued = await _queued(cid)
    # 90 h / 22 h = 4 candidati, tre regioni ciascuno, tutti sul gradino pieno.
    assert len(queued) == 12 and {f for _e, _c, f, _s in queued} == {"calibration"}
    await _drain(cid)
    row = await repo.get(cid)
    assert row is not None and row.status == "done" and row.selected_on == "calibration"


async def test_one_campaign_at_a_time_per_hazard_and_strategy(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    await lab_campaign.start("landslide", "halving", actor="test")
    with pytest.raises(Exception, match="lab_campaigns_running_idx"):
        await lab_campaign.start("landslide", "halving", actor="test")
    await lab_campaign.start("landslide", "random", actor="test")


async def test_a_sealed_period_opened_later_is_refused_by_the_broker(
    reset_db: None, pg_pool: object, five_candidates: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    for eid, cand, _f, _s in await _queued(cid):
        await _finish(eid, cand)

    async def sealed(hazard: str) -> date:
        return date(2019, 6, 1)

    monkeypatch.setattr(lab_campaign, "_sealed_from", sealed)
    await lab_campaign.advance(cid, today=TODAY)
    assert await _queued(cid) == []
    row = await repo.get(cid)
    assert row is not None and row.status == "done" and row.selected is None
    reasons = [m["reason"] for m in row.state["measurements"] if m["fidelity"] == "regions"]
    assert reasons and "sigillato" in reasons[0]


async def test_cancel_stops_the_campaign_and_its_queued_runs(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    cancelled = await repo.cancel(cid)
    assert len(cancelled) == 5
    assert await _queued(cid) == []
    await lab_campaign.advance_all()
    row = await repo.get(cid)
    assert row is not None and row.status == "cancelled"


async def test_a_changed_config_stops_advancing(
    reset_db: None, pg_pool: object, five_candidates: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    for eid, cand, _f, _s in await _queued(cid):
        await _finish(eid, cand)
    monkeypatch.setattr(lab_campaign.lc, "config_sha256", lambda: "altro")
    await lab_campaign.advance(cid, today=TODAY)
    row = await repo.get(cid)
    assert row is not None and row.status == "running" and row.state["measurements"] == []


async def test_the_cli_lists_and_shows_why_each_candidate_stopped(
    reset_db: None,
    pg_pool: object,
    five_candidates: None,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import argparse

    async def noop() -> None:
        return None

    monkeypatch.setattr("limen.data.db.init_pool", noop)
    monkeypatch.setattr("limen.data.db.close_pool", noop)
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    await _drain(cid)
    assert await lab_campaign.run(argparse.Namespace(campaign_action="list")) == 0
    listed = capsys.readouterr().out
    assert "halving" in listed and "vincitore 0.2 su calibration (recall 60.0%)" in listed
    assert await lab_campaign.run(argparse.Namespace(campaign_action="show", id=cid)) == 0
    shown = capsys.readouterr().out
    assert "riusate" in shown and "pruned" in shown and "selected" in shown


async def test_cancel_keeps_the_runs_another_running_campaign_reuses(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    halving = await lab_campaign.start("landslide", "halving", actor="test")
    rnd = await lab_campaign.start("landslide", "random", actor="test")
    async with acquire() as conn:
        shared = await conn.fetchval(
            "SELECT count(*) FROM lab_campaign_runs WHERE campaign_id = $1 AND reused", rnd
        )
    assert shared == 4  # le Ligurie dello screening, riusate dal random
    cancelled = await repo.cancel(halving)
    assert len(cancelled) == 1  # la sola Liguria che il random non usa
    assert len(await _queued(rnd)) == 12


async def test_an_evaluation_made_only_of_finished_runs_is_reported_at_once(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    rnd = await lab_campaign.start("landslide", "random", actor="test")
    await _drain(rnd)
    halving = await lab_campaign.start("landslide", "halving", actor="test")
    # Le Ligurie dei quattro candidati del random sono già finite: riusate e
    # riportate nello stesso avanzamento, in coda resta solo il quinto.
    assert len(await _queued(halving)) == 1
    async with acquire() as conn:
        n = await conn.fetchval(
            "SELECT jsonb_array_length(state->'measurements') FROM lab_campaigns WHERE id = $1",
            halving,
        )
    assert n == 4


async def test_a_failed_run_costs_its_time(
    reset_db: None, pg_pool: object, five_candidates: None
) -> None:
    cid = await lab_campaign.start("landslide", "halving", actor="test")
    queued = await _queued(cid)
    for eid, cand, _f, _s in queued:
        await _finish(eid, cand, hours=2.0, failed=cand == "0.1")
    await lab_campaign.advance(cid, today=TODAY)
    row = await repo.get(cid)
    assert row is not None and row.spent_hours == pytest.approx(10.0)
