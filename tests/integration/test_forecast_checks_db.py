"""I conteggi dei controlli e il secondo conteggio del collaudo, su un Postgres vero (#1048)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi import Response

from limen.cli.seed import run as run_seed
from limen.core import forecast_acceptance as fa
from limen.core.event_corrections import report_id, verification_reports
from limen.core.forecast_checks import FACTS
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import esperimenti_repo
from limen.data.repos import forecast_checks_repo as repo
from limen.data.repos import quality_checks_repo as rows
from limen.mcp import tools
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

H = HazardType.FLOOD
DAY = date(2027, 2, 10)
A, B, C, D = "999201", "999202", "999203", "999204"
MIDNIGHT = datetime(2027, 2, 9, 23, tzinfo=UTC)


async def _put(
    conn: Any, istat: str, day: date, horizon: int, alert: bool | None, at: datetime
) -> None:
    await conn.execute(
        "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff, alert,"
        " computed_at) VALUES ($1, $2::hazard_type, $3, $4, $5, 0.5, $6, $7)",
        istat,
        H.value,
        day,
        horizon,
        None if alert is None else 0.7 if alert else 0.1,
        alert,
        at,
    )


@pytest.fixture
async def forecasts(pg_pool: object) -> Any:
    await run_seed(only=[SEED_SMALL_AOI])
    sql = "DELETE FROM comune_alerts WHERE istat_code LIKE '9992%'"
    async with acquire() as conn:
        await conn.execute("SELECT ensure_partitions('comune_alerts', $1::date, $1::date)", DAY)
        await conn.execute(sql)
        # Un comune vero senza nessuna riga: quel giorno è non misurato.
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('999299', 'Vuoto', $1,"
            " ST_Multi(ST_Expand(ST_SetSRID(ST_MakePoint(7.3, 45.7), 4326), 0.004)))"
            " ON CONFLICT (istat_code) DO NOTHING",
            SEED_SMALL_AOI,
        )
        before = MIDNIGHT - timedelta(hours=3)
        for h in fa.HORIZONS:
            await _put(conn, A, DAY, h, h == 72, before)
            await _put(conn, B, DAY, h, False, before)
            # In allerta solo nella corsa finita a giorno iniziato.
            await _put(conn, C, DAY, h, h == 24, MIDNIGHT if h == 24 else before)
            await _put(conn, D, DAY, h, None if h == 48 else True, before)
    yield
    async with acquire() as conn:
        await conn.execute(sql)
        await conn.execute("DELETE FROM comuni WHERE istat_code = '999299'")
        await conn.execute(
            "DELETE FROM dataset_versions WHERE source IN ('fact_check', 'event_review')"
        )


async def test_the_two_counts_agree_on_every_case(forecasts: None) -> None:
    events = tuple(
        fa.AcceptanceEvent(f"e{k}", DAY, "inverno", "ep", places, 2, "esercizio")
        for k, places in enumerate([(A,), (B,), (C,), (D,), (A, B), (A, D), ("999299",)])
    )
    end = DAY + timedelta(days=1)
    days, totals = await rows.day_states(H, DAY, end, {c for e in events for c in e.comuni})
    assert {c: days[c].get(DAY) for c in (A, B, C, D)} == {
        A: "alert",
        B: "calm",
        C: "late",
        D: "not_measured",
    }
    mine = fa.count(fa.AcceptanceInputs(H, events, days, totals, {DAY: "inverno"}, None, None))
    assert mine["events_caught"] == 2 and mine["events_not_measured"] == 3
    async with acquire() as conn:
        known = await conn.fetchval("SELECT count(*) FROM comuni")
    assert known > 0 and mine["comune_days_not_measured"] == known + 1
    assert await rows.second_count(H, DAY, end, [(e.slug, e.day, e.comuni) for e in events]) == mine


async def test_the_reads_answer_on_an_empty_registry(forecasts: None) -> None:
    facts = await repo.read_facts(DAY)
    assert set(facts) == set(FACTS)
    assert None not in facts.values()
    signals, last = await rows.signals(DAY - timedelta(days=30))
    assert signals == [] and set(last) == {"rain", "fire", "water"}
    assert await rows.stored_scores(H, MIDNIGHT, 5, 1) == []
    assert await rows.sources_and_changes(["nessuno"]) == {}


async def test_a_fact_check_day_stays_attended(forecasts: None) -> None:
    assert await repo.record_fact_check(DAY, unattended=True, events=0, searches=12)
    assert (await repo.read_facts(DAY))["fact_check_streak"] == 1
    assert not await repo.record_fact_check(DAY, unattended=False, events=1, searches=3)
    # Una seconda corsa da sola non cancella l'intervento.
    assert not await repo.record_fact_check(DAY, unattended=True, events=1, searches=3)
    assert (await repo.read_facts(DAY))["fact_check_streak"] == 0


async def test_the_comparison_matures_on_the_exact_day_and_is_queued_once(
    forecasts: None,
) -> None:
    async def due(today: date) -> list[Any]:
        return [r for r in await repo.due_runs(today) if r.comando == "forecast-vs-bulletin"]

    # Gli ultimi tre giorni aspettano ancora le notizie: DAY entra al quarto.
    assert await due(DAY + timedelta(days=3)) == []
    runs = await due(DAY + timedelta(days=4))
    assert len(runs) == 1
    try:
        assert await esperimenti_repo.accoda_se_nuove(runs) == 1
        assert await esperimenti_repo.accoda_se_nuove(runs) == 0
        (c,) = [c for c in (await repo.statuses())["checks"] if c["id"] == "bulletin_comparison"]
        assert c["last_run"] is None
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM esperimenti WHERE nome = $1", runs[0].nome)


async def test_the_last_review_of_an_event_counts(forecasts: None) -> None:
    await repo.record_review("x", DAY, ok=False, note="comune sbagliato")
    await repo.record_review("x", DAY + timedelta(days=1), ok=True, note="corretto")
    assert (await repo.reviews())["x"][0] is True


@pytest.mark.parametrize("hazard", list(HazardType))
async def test_a_correction_cancels_the_review_until_it_is_redone(
    forecasts: None, hazard: HazardType
) -> None:
    slug = f"prova-riletture-{hazard.value}"
    (report, *_) = verification_reports(slug, hazard, MIDNIGHT, ("072006",), "T1")
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO verifiche_eventi (slug, hazard_type, esito, motivo, evento_at,"
            " precisione_ora, luogo, regione, comuni, geom, precisione_luogo, fonti, misura,"
            " aggiornato_at) VALUES ($1, $2::hazard_type, 'mancata', 'prova', $3, 'T1', 'x', 'x',"
            " ARRAY['072006'], ST_SetSRID(ST_MakePoint(16.8, 41.1), 4326), 'P10', '[]', '{}',"
            " now() - interval '1 day')",
            slug,
            hazard.value,
            MIDNIGHT,
        )
    try:
        # Tutto nello stesso giorno: sbagliato, corretto, riletto.
        await repo.record_review(slug, DAY, ok=False, note="data")
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO event_corrections (hazard_type, event_id, field, old_value,"
                " new_value, reason, actor, at) VALUES ($1::hazard_type, $2, 'occurred_at',"
                " '\"2027-02-09T23:00:00+00:00\"', '\"2027-02-10T23:00:00+00:00\"', 'prova',"
                " 'test', clock_timestamp())",
                hazard.value,
                report_id(report),
            )
        changed = (await rows.sources_and_changes([slug]))[slug][1]
        assert (await repo.reviews())[slug][1] < changed
        await repo.record_review(slug, DAY, ok=True, note="corretta")
        ok, at = (await repo.reviews())[slug]
        assert ok and at > changed
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM event_corrections WHERE reason = 'prova'")
            await conn.execute("DELETE FROM verifiche_eventi WHERE slug = $1", slug)


async def test_command_tool_and_page_show_the_same_states(forecasts: None) -> None:
    # `lab_api.rest` si importa solo attraverso l'API: da solo gira in tondo.
    from limen.api.endpoints.lab import router

    forecast_checks = next(
        r.endpoint for r in router.routes if getattr(r, "path", "") == "/api/lab/forecast-checks"
    )
    from_repo, from_mcp, from_api = (
        [(c["id"], c["state"], c["progress"]) for c in answer["checks"]]
        for answer in (
            await repo.statuses(),
            await tools.checks_status(),
            await forecast_checks(Response()),
        )
    )
    assert from_repo == from_mcp == from_api
