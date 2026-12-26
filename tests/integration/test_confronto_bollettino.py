"""La previsione del giorno prima, letta da ``comune_alerts`` (#1054)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from dpc_radar.bulletins import Bulletin, Zone
from shapely.geometry import MultiPolygon, box

from limen.cli import disagreements, forecast_vs_bulletin
from limen.cli.seed import run as run_seed
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import comune_alerts_repo
from limen.integrations.dpc import bollettini
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration


async def test_si_legge_solo_la_riga_a_24_ore_di_quel_giorno(reset_db: None) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    calcolata = datetime(2026, 12, 25, 17, tzinfo=UTC)
    try:
        async with acquire() as conn:
            await conn.executemany(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $1, $2,"
                " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
                [("999201", SEED_SMALL_AOI), ("999202", SEED_SMALL_AOI)],
            )
            await conn.executemany(
                "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value,"
                " cutoff, alert, computed_at)"
                " VALUES ('999201', 'landslide', $1, $2, $3::float8, 0.35, $3::float8 >= 0.35, $4)",
                [
                    (date(2026, 12, 26), 24, 0.5, calcolata),
                    (date(2026, 12, 26), 0, 0.1, calcolata),
                    (date(2026, 12, 26), 48, 0.2, calcolata),
                    (date(2026, 12, 27), 24, 0.3, calcolata),
                ],
            )
        con, senza = await comune_alerts_repo.previsione_del_giorno_prima(
            HazardType.LANDSLIDE, date(2026, 12, 26), ["999201", "999202"]
        )
        assert (con.valore, con.avviso, con.calcolata) == (0.5, True, calcolata)
        assert (senza.istat, senza.avviso, senza.calcolata) == ("999202", None, None)
        assert senza.lon == pytest.approx(15.05)
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM comune_alerts WHERE istat_code LIKE '9992%'")
            await conn.execute("DELETE FROM comuni WHERE istat_code LIKE '9992%'")


async def test_il_rapporto_da_registro_e_previsioni_salvate(
    reset_db: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    monkeypatch.setattr(forecast_vs_bulletin, "REPORTS_DIR", tmp_path)
    giorno = date(2026, 12, 20)

    async def nomi() -> list[str]:
        return ["20261219_1500_today.json"]

    async def scarica(nome: str) -> Bulletin:
        zona = Zone(
            valid=giorno,
            name="Z",
            level=0,
            hydrogeological=0,
            hydraulic=0,
            thunderstorms=0,
            municipalities=(),
            geometry=MultiPolygon([box(14.9, 40.9, 15.2, 41.2)]),
        )
        return Bulletin(name=nome, issued=datetime(2026, 12, 19, 14, tzinfo=UTC), zones=[zona])

    monkeypatch.setattr(bollettini, "nomi", nomi)
    monkeypatch.setattr(bollettini, "scarica", scarica)
    try:
        async with acquire() as conn:
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('999201', 'a', $1,"
                " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
                SEED_SMALL_AOI,
            )
            await conn.execute(
                "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value,"
                " cutoff, alert, computed_at)"
                " VALUES ('999201', 'landslide', $1, 24, 0.5, 0.35, true, $2)",
                giorno,
                datetime(2026, 12, 19, 17, tzinfo=UTC),
            )
            await conn.execute(
                "INSERT INTO verifiche_eventi (slug, hazard_type, esito, evento_at,"
                " precisione_ora, luogo, comuni, misura)"
                " VALUES ('prova-1054', 'landslide', 'non_verificabile', $1, 'T1', 'qui',"
                " '{999201}', '{}')",
                datetime(2026, 12, 20, 11, tzinfo=UTC),
            )
        assert await comune_alerts_repo.primo_giorno_previsto() == giorno
        assert await forecast_vs_bulletin.run(None, giorno) == 0
        corpo = (tmp_path / f"limen_e_bollettino_{giorno}_{giorno}.md").read_text("utf-8")
        assert "| solo Limen | 1 |" in corpo
        assert "| Anticipo mediano, visti da entrambi | — | — |" in corpo
        [csv_] = tmp_path.glob("*_disaccordi.csv")
        assert "prova-1054,solo Limen,si,no,0,0" in csv_.read_text("utf-8")

        assert await disagreements.run(None, giorno) == 0
        [cause] = tmp_path.glob("cause_disaccordi_*.csv")
        # L'evento era in avviso: la frana è vista, nessun errore.
        assert cause.read_text("utf-8").splitlines()[1:] == []
        async with acquire() as conn:
            await conn.execute("UPDATE comune_alerts SET alert = false WHERE istat_code = '999201'")
        assert await disagreements.run(None, giorno) == 0
        [riga] = cause.read_text("utf-8").splitlines()[1:]
        assert riga.startswith("landslide,evento mancato,2026-12-20,qui,prova-1054,non si può dire")

        async def vuoto() -> list[str]:
            return []

        monkeypatch.setattr(bollettini, "nomi", vuoto)
        assert await forecast_vs_bulletin.run(None, giorno) == 1
    finally:
        async with acquire() as conn:
            await conn.execute("DELETE FROM verifiche_eventi WHERE slug = 'prova-1054'")
            await conn.execute("DELETE FROM comune_alerts WHERE istat_code LIKE '9992%'")
            await conn.execute("DELETE FROM comuni WHERE istat_code LIKE '9992%'")
