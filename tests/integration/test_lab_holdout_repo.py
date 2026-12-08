"""Holdout sigillato e registro delle esposizioni contro un PostgreSQL vero (#873, migr. 109)."""

from __future__ import annotations

from datetime import date

import pytest

from limen.core.lab import ExposureWindow
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_holdout_repo as holdout

pytestmark = pytest.mark.integration

#: Il congelamento seminato dalla migrazione: dal 7/12/2026, tre tentativi.
_SIGILLATO = ExposureWindow(date(2026, 11, 1), date(2027, 1, 31), tuning=True)


async def _nuovo(nome: str) -> int:
    return await repo.aggiungi(
        repo.Nuova(
            nome=nome,
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": "it-liguria", "LIMEN_BACKTEST_START": nome},
        )
    )


async def _esponi(eid: int, finestra: ExposureWindow = _SIGILLATO) -> bool:
    return await holdout.register_exposure(eid, 1, "backtest", "landslide", "it-liguria", finestra)


async def test_una_finestra_passata_non_tocca_il_periodo_sigillato(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _nuovo("passato")
    assert not await _esponi(eid, ExposureWindow(date(2024, 1, 1), date(2025, 12, 31), True))
    [frana] = [h for h in await holdout.open_holdouts() if h.hazard_type == "landslide"]
    assert frana.final_attempts_used == 0


async def test_il_budget_dei_tentativi_finali_si_esaurisce(reset_db: None, pg_pool: object) -> None:
    ids = [await _nuovo(f"t{i}") for i in range(4)]
    for eid in ids[:3]:
        assert await _esponi(eid)
    # Ripetere una corsa caduta non spende un secondo tentativo.
    assert await _esponi(ids[0])
    with pytest.raises(holdout.HoldoutExhaustedError):
        await _esponi(ids[3])
    [frana] = [h for h in await holdout.open_holdouts() if h.hazard_type == "landslide"]
    assert frana.final_attempts_used == 3


async def test_un_report_legge_il_periodo_senza_spendere(reset_db: None, pg_pool: object) -> None:
    eid = await _nuovo("report")
    assert not await _esponi(eid, ExposureWindow(None, date(2027, 1, 31), tuning=False))


async def test_un_report_trasversale_lascia_traccia_su_ogni_periodo(
    reset_db: None, pg_pool: object
) -> None:
    from limen.data.db import acquire

    eid = await _nuovo("trasversale")
    finestra = ExposureWindow(None, date(2027, 1, 31), tuning=False)
    assert not await holdout.register_exposure(eid, 1, "verifications-report", None, None, finestra)
    async with acquire() as conn:
        periodi = await conn.fetchval(
            "SELECT count(DISTINCT holdout_id) FROM lab_exposures WHERE experiment_id = $1", eid
        )
    assert periodi == 3
