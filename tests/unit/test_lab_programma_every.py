"""Le misure periodiche del programma (#884): `every: day|week`."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from limen.cli import lab as cli_lab
from limen.core.lab import Corsa, leggi_programma, periodic_name, programma, series_missing
from limen.data.repos import esperimenti_repo as repo

_APERTI = ("in_coda", "in_corso")


class _Conn:
    """Un registro finto: dedup per nome (e per identità se non periodica)."""

    def __init__(self, registro: list[repo.Nuova], stati: dict[str, str]) -> None:
        self.registro = registro
        self.stati = stati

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
        if "LIKE" in sql:
            nome, modello = args
            prefisso = modello.removesuffix("%")
            return (
                any(
                    n.nome == nome
                    or (n.nome.startswith(prefisso) and self.stati.get(n.nome) in _APERTI)
                    for n in self.registro
                )
                or None
            )
        if sql.startswith("SELECT 1 FROM esperimenti WHERE nome = $1 OR"):
            nome, ident = args
            return any(n.nome == nome or repo._identita(n) == ident for n in self.registro) or None
        if sql.startswith("SELECT 1 FROM esperimenti WHERE nome = $1"):
            return any(n.nome == args[0] for n in self.registro) or None
        return 1


STATI: dict[str, str] = {}


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> list[repo.Nuova]:
    voci: list[repo.Nuova] = []
    conn = _Conn(voci, STATI)
    STATI.clear()

    class _Acq:
        async def __aenter__(self) -> _Conn:
            return conn

        async def __aexit__(self, *a: object) -> None:
            return None

    monkeypatch.setattr(repo, "acquire", lambda: _Acq())
    orig = repo._valori

    def _inserisci(n: repo.Nuova) -> tuple[Any, ...]:
        voci.append(n)
        STATI[n.nome] = "in_coda"
        return orig(n)

    monkeypatch.setattr(repo, "_valori", _inserisci)

    async def _nessun_controllo(_: date) -> list[repo.Nuova]:
        return []

    monkeypatch.setattr(cli_lab.forecast_checks_repo, "due_runs", _nessun_controllo)
    return voci


def _programma_con(monkeypatch: pytest.MonkeyPatch, **extra: Any) -> None:
    corsa = Corsa(nome="M", comando="verifications-report", **extra)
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
    STATI["M · 2026-12-08"] = "finito"
    assert await cli_lab.accoda_programma(date(2026, 12, 9)) == 1
    assert [n.nome for n in registro] == ["M · 2026-12-08", "M · 2026-12-09"]


@pytest.mark.parametrize("aperto", ["in_coda", "in_corso"])
async def test_no_new_row_while_previous_period_is_open(
    registro: list[repo.Nuova], monkeypatch: pytest.MonkeyPatch, aperto: str
) -> None:
    _programma_con(monkeypatch, every="day")
    await cli_lab.accoda_programma(date(2026, 12, 8))
    STATI["M · 2026-12-08"] = aperto
    assert await cli_lab.accoda_programma(date(2026, 12, 9)) == 0


@pytest.mark.parametrize("chiuso", ["finito", "fallito"])
async def test_new_row_once_previous_period_is_closed(
    registro: list[repo.Nuova], monkeypatch: pytest.MonkeyPatch, chiuso: str
) -> None:
    _programma_con(monkeypatch, every="day")
    await cli_lab.accoda_programma(date(2026, 12, 8))
    STATI["M · 2026-12-08"] = chiuso
    assert await cli_lab.accoda_programma(date(2026, 12, 9)) == 1


def test_like_pattern_is_escaped() -> None:
    assert repo._escape_like("a_b%c\\d") == "a\\_b\\%c\\\\d"


def test_benchmark_without_series_is_reported_missing(tmp_path: Any) -> None:
    glob_vuoto = str(tmp_path / "**" / "serie_*.csv.gz")
    assert series_missing("benchmark", {"LIMEN_BENCHMARK_SERIE": glob_vuoto}) == glob_vuoto
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "serie_a.csv.gz").write_bytes(b"")
    assert series_missing("benchmark", {"LIMEN_BENCHMARK_SERIE": glob_vuoto}) is None
    assert series_missing("benchmark", {"LIMEN_BENCHMARK_SERIE": "dopo:serie_*.gz"}) is None
    assert series_missing("backtest", {"LIMEN_BENCHMARK_SERIE": glob_vuoto}) is None


async def test_benchmark_without_series_ends_annullato(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    chiusure: list[dict[str, Any]] = []

    async def _chiudi(_id: int, **kw: Any) -> None:
        chiusure.append(kw)

    monkeypatch.setattr(repo, "chiudi", _chiudi)
    glob_vuoto = "/var/lib/limen/reports/lab/**/serie_inesistente_*.csv.gz"
    esp = SimpleNamespace(
        id=1,
        comando="benchmark",
        hazard_type="landslide",
        argomenti=[],
        dipende_da=[],
        parametri={"LIMEN_BENCHMARK_SERIE": glob_vuoto, "LIMEN_BENCHMARK_PERICOLO": "landslide"},
    )
    # Un SimpleNamespace al posto delle impostazioni del lab: basta la cartella.
    esito = await cli_lab.esegui_uno(esp, SimpleNamespace(cartella=tmp_path), runner="r")  # type: ignore[arg-type]
    assert esito == "annullato"
    assert chiusure[0]["stato"] == "annullato"
    assert chiusure[0]["errore"] == f"nessuna serie trovata per {glob_vuoto}"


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
    assert cadenza["verifications-report"] == "day"
    assert cadenza["shadow-report"] == "week"
    assert cadenza["benchmark"] == "week"
    assert cadenza["prospective-shadow"] == "week"
    assert cadenza["active-health"] == "day"


def test_every_rejects_unknown_period() -> None:
    with pytest.raises(ValueError):
        leggi_programma(
            "issue:\n- numero: 1\n  titolo: t\n  corse:\n"
            "  - {nome: x, comando: verifications-report, every: year}\n"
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

    async def _accoda(oggi: date | None = None, **_k: object) -> int:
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

    async def _non_in_pausa() -> bool:
        return False

    from limen.core import lab_control

    monkeypatch.setattr(lab_control, "is_paused", _non_in_pausa)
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
        # `cfg` è un SimpleNamespace al posto delle impostazioni del lab.
        await cli_lab._ciclo(cfg, "r", oggi=lambda: next(giorni))  # type: ignore[arg-type]
    assert chiamate == [date(2026, 12, 8), date(2026, 12, 9)]


async def _zero() -> int:
    return 0
