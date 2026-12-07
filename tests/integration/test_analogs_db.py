"""La memoria degli eventi (#829) contro un Postgres vero: luoghi, firme, CLI."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from limen.cli import analogs as cli
from limen.cli.seed import run as run_seed
from limen.core import analogs as an
from limen.data.db import acquire
from limen.data.repos import analogs_repo
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

AT = datetime(2024, 10, 20, 12, tzinfo=UTC)
VECCHIO = datetime(2023, 10, 15, 12, tzinfo=UTC)
PASSO = 0.25


def _nodo(x: float) -> float:
    return round(x / PASSO) * PASSO


async def _pulisci() -> None:
    # reset_db non svuota landslide_events.
    async with acquire() as conn:
        await conn.execute("DELETE FROM landslide_events WHERE id LIKE 'an-%'")


async def _pioggia(lon: float, lat: float, ultimo: date, giorni: int, mm: float) -> None:
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO fwi_state (node_lon, node_lat, day, ffmc, dmc, dc, isi, bui, fwi,"
            " rain_24h_mm) VALUES ($1, $2, $3, 85, 10, 100, 3, 15, $4, $5)"
            " ON CONFLICT DO NOTHING",
            [
                (_nodo(lon), _nodo(lat), ultimo - timedelta(days=i), 7.0 + i, mm)
                for i in range(giorni)
            ],
        )


async def _seed() -> tuple[str, str, tuple[float, float], tuple[float, float]]:
    await run_seed(only=[SEED_SMALL_AOI])
    await _pulisci()
    async with acquire() as conn:
        celle = await conn.fetch(
            "SELECT id, ST_X(centroid) AS lon, ST_Y(centroid) AS lat FROM grid_cells"
            " WHERE aoi_id = $1 ORDER BY id",
            SEED_SMALL_AOI,
        )
        a, b = celle[0], celle[-1]
        for istat, cella, s in (("999001", a, 0.6), ("999002", b, 0.4)):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $1, $2,"
                " ST_Multi(ST_Expand(ST_SetSRID(ST_MakePoint($3, $4), 4326), 0.004)))",
                istat,
                SEED_SMALL_AOI,
                cella["lon"],
                cella["lat"],
            )
            await conn.execute(
                "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)", cella["id"], istat
            )
            await conn.execute(
                "INSERT INTO cell_static_factors (cell_id, s_static) VALUES ($1, $2)"
                " ON CONFLICT (cell_id) DO UPDATE SET s_static = EXCLUDED.s_static",
                cella["id"],
                s,
            )
        # Lo storico in B, un gemello e la frana della domanda in A.
        await conn.execute(
            "INSERT INTO landslide_events (id, source, event_time, temporal_accuracy,"
            " geographic_accuracy, geom) VALUES"
            " ('an-storico','franeitalia',$1,'T1','P1',ST_SetSRID(ST_MakePoint($2,$3),4326)),"
            " ('an-gemello','franeitalia',$4,'T1','P1',ST_SetSRID(ST_MakePoint($5,$6),4326)),"
            " ('an-domanda','franeitalia',$7,'T1','P1',ST_SetSRID(ST_MakePoint($5,$6),4326))",
            VECCHIO,
            b["lon"],
            b["lat"],
            AT - timedelta(days=2),
            a["lon"],
            a["lat"],
            AT,
        )
    return a["id"], b["id"], (a["lon"], a["lat"]), (b["lon"], b["lat"])


async def test_luoghi_e_firme(reset_db: None, pg_pool: object) -> None:
    cella_a, _, (lon_a, lat_a), (lon_b, lat_b) = await _seed()
    try:
        w = an.config().trigger
        giorni = w.accumulation_days + w.antecedent_days
        await _pioggia(lon_a, lat_a, AT.date(), giorni, 5.0)
        # Una finestra bucata: manca un giorno dell'antecedente.
        await _pioggia(lon_b, lat_b, VECCHIO.date(), giorni - 1, 5.0)

        luoghi = await analogs_repo.comune_places(["999001", "999002", "nessuno"], "s_static")
        assert set(luoghi) == {"999001", "999002"}
        assert luoghi["999001"].static == pytest.approx(0.6)
        assert luoghi["999001"].region == SEED_SMALL_AOI
        cella = await analogs_repo.cell_place(cella_a, "s_static")
        assert cella is not None and cella.istat == "999001"
        assert cella.static == pytest.approx(0.6)

        piena, bucata, vuota = await analogs_repo.signatures(
            [
                (lon_a, lat_a, AT.date()),
                (lon_b, lat_b, VECCHIO.date()),
                (lon_a, lat_a, date(2010, 1, 1)),
            ],
            w,
        )
        assert piena.rain_mm == pytest.approx(5.0 * w.accumulation_days)
        assert piena.antecedent_mm == pytest.approx(5.0 * w.antecedent_days)
        assert piena.fwi == pytest.approx(7.0)
        assert bucata.rain_mm == pytest.approx(5.0 * w.accumulation_days)
        assert bucata.antecedent_mm is None
        assert vuota == an.Signature()
    finally:
        await _pulisci()


def _corpo(out: str) -> dict[str, Any]:
    """Il JSON della CLI; nei test anche i log di structlog finiscono su stdout."""
    righe = [r for r in out.splitlines() if r.startswith("{") and '"advisory"' in r]
    assert len(righe) == 1, out
    corpo: dict[str, Any] = json.loads(righe[0])
    return corpo


async def test_la_cli_non_restituisce_la_domanda_ne_il_gemello(
    reset_db: None, pg_pool: object, capsys: pytest.CaptureFixture[str]
) -> None:
    await _seed()
    args = argparse.Namespace(
        hazard="landslide",
        istat="999001",
        cell=None,
        at=AT.isoformat(),
        k=5,
        purpose="operational",
        exclude_episode=[],
        catalogue=None,
    )
    try:
        assert await cli.run(args) == 0
        operativo = _corpo(capsys.readouterr().out)
        # Calibrazione: il 2023 è nel periodo di prova delle frane, quindi niente.
        args.purpose = "calibration"
        assert await cli.run(args) == 0
        calibrazione = _corpo(capsys.readouterr().out)
    finally:
        await _pulisci()
    assert operativo["advisory"] is True
    assert [a["key"] for a in operativo["analogs"]] == ["an-storico"]
    assert operativo["exclusions"]["not_before_cutoff"] == 2
    assert calibrazione["analogs"] == []
    assert calibrazione["exclusions"]["frozen_period"] == 1
