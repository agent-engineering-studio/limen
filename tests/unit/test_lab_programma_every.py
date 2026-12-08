"""Le misure periodiche del programma (#884): `every: day|week`."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from limen.cli import lab as cli_lab
from limen.core.lab import Corsa, leggi_programma, periodic_name, programma
from limen.data.repos import esperimenti_repo as repo


class _Conn:
    """Un registro finto: dedup per nome (e per identità se non periodica)."""

    def __init__(self, registro: list[repo.Nuova]) -> None:
        self.registro = registro

    def transaction(self) -> Any:
        class _T:
            async def __aenter__(self_) -> None:  # noqa: N805
                return None

            async def __aexit__(self_, *a: object) -> None:  # noqa: N805
                return None

        return _T()

    async def execute(self, *_a: object) -> None:
        return None

    async def fetchval(self, sql: str, *args: Any) -> Any:
        if sql.startswith("SELECT 1 FROM esperimenti WHERE nome = $1 OR"):
            nome, ident = args
            return any(n.nome == nome or repo._identita(n) == ident for n in self.registro) or None
        if sql.startswith("SELECT 1 FROM esperimenti WHERE nome = $1"):
            return any(n.nome == args[0] for n in self.registro) or None
        return 1


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> list[repo.Nuova]:
    voci: list[repo.Nuova] = []
    conn = _Conn(voci)

    class _Acq:
        async def __aenter__(self) -> _Conn:
            return conn

        async def __aexit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(repo, "acquire", lambda: _Acq())
    orig = repo._valori

    def _inserisci(n: repo.Nuova) -> tuple[Any, ...]:
        voci.append(n)
        return orig(n)

    monkeypatch.setattr(repo, "_valori", _inserisci)
    return voci


def _programma_con(monkeypatch: pytest.MonkeyPatch, **extra: Any) -> None:
    corsa = Corsa(nome="M", comando="verifiche-report", **extra)
    prog = SimpleNamespace(issue=[SimpleNamespace(numero=1, corse=[corsa])])
    monkeypatch.setattr(cli_lab, "programma", lambda: prog)


def test_weekly_name_iso_week() -> None:
    assert periodic_name("M", "week", date(2026, 12, 8)) == "M · 2026-W50"
    # Il 1 gennaio 2027 è ancora nella settimana 53 del 2026.
    assert periodic_name("M", "week", date(2027, 1, 1)) == "M · 2026-W53"
    assert periodic_name("M", "day", date(2026, 12, 8)) == "M · 2026-12-08"


async def test_daily_run_enqueued_once_per_day(
    registro: list[repo.Nuova], monkeypatch: pytest.MonkeyPatch
) -> None:
    _programma_con(monkeypatch, every="day")
    assert await cli_lab.accoda_programma(date(2026, 12, 8)) == 1
    assert await cli_lab.accoda_programma(date(2026, 12, 8)) == 0
    assert await cli_lab.accoda_programma(date(2026, 12, 9)) == 1
    assert [n.nome for n in registro] == ["M · 2026-12-08", "M · 2026-12-09"]


async def test_one_shot_entry_keeps_name_and_identity_dedup(
    registro: list[repo.Nuova], monkeypatch: pytest.MonkeyPatch
) -> None:
    _programma_con(monkeypatch)
    assert await cli_lab.accoda_programma(date(2026, 12, 8)) == 1
    assert await cli_lab.accoda_programma(date(2026, 12, 9)) == 0
    assert [n.nome for n in registro] == ["M"]
    assert registro[0].periodica is False


def test_programma_has_periodic_entries() -> None:
    cadenza = {
        c.comando: c.every for i in programma().issue for c in i.corse if c.every is not None
    }
    assert cadenza["verifiche-report"] == "day"
    assert cadenza["shadow-report"] == "week"
    assert cadenza["benchmark"] == "week"


def test_every_rejects_unknown_period() -> None:
    with pytest.raises(ValueError):
        leggi_programma(
            "issue:\n- numero: 1\n  titolo: t\n  corse:\n"
            "  - {nome: x, comando: verifiche-report, every: month}\n"
        )


class _FineError(Exception):
    pass


async def test_ciclo_requeues_programme_on_utc_day_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    giorni: Iterator[date] = iter([date(2026, 12, 8), date(2026, 12, 8), date(2026, 12, 9)])
    chiamate: list[date] = []

    class _Acq:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *a: object) -> None:
            return None

    async def _niente(*_a: object, **_k: object) -> Any:
        return None

    async def _mancanti(_c: object) -> list[str]:
        return []

    async def _accoda(oggi: date | None = None) -> int:
        assert oggi is not None
        chiamate.append(oggi)
        return 0

    async def _scegli() -> Any:
        return SimpleNamespace(chosen=None, blocked={}, ranked=[])

    async def _dorme(_s: float) -> None:
        if len(chiamate) == 2:
            raise _FineError

    import limen.cli.lab_campaign as campagna
    import limen.data.db as db
    import limen.data.migrate as migrate

    monkeypatch.setattr(db, "acquire", lambda: _Acq())
    monkeypatch.setattr(migrate, "migrazioni_mancanti", _mancanti)
    monkeypatch.setattr(repo, "completa_identita", lambda: _zero())
    monkeypatch.setattr(repo, "scegli", _scegli)
    monkeypatch.setattr(campagna, "advance_all", _niente)
    monkeypatch.setattr(cli_lab, "accoda_programma", _accoda)
    monkeypatch.setattr(cli_lab, "_controlla_interrotti", _niente)
    monkeypatch.setattr(asyncio, "sleep", _dorme)

    cfg = SimpleNamespace(cartella="/tmp/x", intervallo_secondi=0)
    with pytest.raises(_FineError):
        await cli_lab._ciclo(cfg, "r", oggi=lambda: next(giorni))  # type: ignore[arg-type]
    assert chiamate == [date(2026, 12, 8), date(2026, 12, 9)]


async def _zero() -> int:
    return 0
