"""Le due letture nuove della vista «Oggi» contro un Postgres vero (#1020)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import pytest

from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo, esperimenti_repo

pytestmark = pytest.mark.integration

H = HazardType.WILDFIRE
START = date(2031, 6, 1)
END = START + timedelta(days=5)
COMMAND = "test-mediana-1020"


async def _clean(conn: Any) -> None:
    await conn.execute(
        "DELETE FROM comune_alerts WHERE hazard_type = 'wildfire' AND day >= $1 AND day < $2",
        START,
        END,
    )
    await conn.execute("DELETE FROM esperimenti WHERE comando = $1", COMMAND)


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


async def test_alert_days_keeps_only_measured_alerts_at_horizon_zero(clean: None) -> None:
    rows = [
        ("999501", START, 0, 0.9, True),
        ("999502", START, 0, 0.1, False),
        ("999503", START, 0, None, None),  # non misurato: non è un'allerta
        ("999504", START, 24, 0.9, True),  # previsione: non conta
        ("999505", START + timedelta(days=1), 0, 0.8, True),
    ]
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value,"
            " cutoff, alert) VALUES ($1, 'wildfire', $2, $3, $4, 0.24, $5)",
            rows,
        )
    first, days, measured = await comune_alerts_repo.alert_days(H, START)
    assert first == START
    assert sorted(days) == [("999501", START), ("999505", START + timedelta(days=1))]
    # Misurati: le due allerte e la riga calma, non quella senza valore.
    assert measured == {f"{START:%Y-%m}": 3}
    _, later, _ = await comune_alerts_repo.alert_days(H, START + timedelta(days=1))
    assert ("999501", START) not in later


async def test_median_hours_by_command_reads_finished_runs_only(clean: None) -> None:
    async with acquire() as conn:
        for hours, state in ((2, "finito"), (4, "finito"), (6, "finito"), (50, "fallito")):
            await conn.execute(
                "INSERT INTO esperimenti (nome, comando, parametri, stato, iniziato_at,"
                " finito_at) VALUES ($1, $2, '{}', $3, now() - make_interval(hours => $4),"
                " now())",
                f"mediana {hours} {state}",
                COMMAND,
                state,
                hours,
            )
    medians = await esperimenti_repo.median_hours_by_command(60)
    assert medians[COMMAND] == pytest.approx(4.0)
