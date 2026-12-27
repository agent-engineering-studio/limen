"""Gli antecedenti della regione chiedono lo stesso modello della pioggia (#1066)."""

from __future__ import annotations

import ast
import inspect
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


def test_la_replica_passa_il_modello_della_pioggia() -> None:
    chiamate = [
        n
        for n in ast.walk(ast.parse(inspect.getsource(backtest)))
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "_antecedenti_regione"
    ]
    assert chiamate
    for c in chiamate:
        assert {k.arg: ast.unparse(k.value) for k in c.keywords}["model"] == "rain_model"


def test_suolo_misurato_distingue_il_vuoto() -> None:
    ora = datetime(2008, 12, 1, tzinfo=UTC)
    vuoto = backtest.Antecedenti(pioggia_giorno={ora.date(): 3.0}, umidita=[])
    pieno = backtest.Antecedenti(pioggia_giorno={}, umidita=[(ora, 0.3)])
    assert not backtest.suolo_misurato([None, vuoto])
    assert backtest.suolo_misurato([None, vuoto, pieno])
