"""Gli antecedenti della regione chiedono lo stesso modello della pioggia (#1066)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from limen.cli import backtest


async def test_gli_antecedenti_nominano_il_modello(monkeypatch: pytest.MonkeyPatch) -> None:
    chieste: list[dict[str, Any]] = []

    class Finto:
        async def get_meteo_snapshot(self, **kw: Any) -> None:
            chieste.append(kw)

    monkeypatch.setattr(backtest, "OpenMeteoHttpClient", Finto)
    giorno = datetime(2008, 12, 1, tzinfo=UTC)
    esito = await backtest._antecedenti_regione(
        "it-umbria", (12.0, 42.0, 13.0, 43.0), giorno, giorno, model="era5"
    )
    assert esito is None
    assert chieste[0]["model"] == "era5"
    assert chieste[0]["use_archive"] is True
