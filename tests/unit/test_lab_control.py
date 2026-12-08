"""La supervisione del laboratorio (#884): pausa, token, registro delle azioni."""

from __future__ import annotations

import asyncio
from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from limen.cli import lab as cli_lab
from limen.cli import lab_azioni, lab_params, lab_review
from limen.core import lab_control
from limen.core.lab_control import AdminAuthError, Esito
from limen.data.repos import esperimenti_repo as repo
from limen.lab_api import mcp as lab_mcp


class _FineError(Exception):
    pass


class _Acq:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *a: object) -> None:
        return None


async def test_paused_queue_starts_nothing_but_running_finishes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stato = {"paused": False}
    eventi: list[str] = []

    async def _niente(*_a: object, **_k: object) -> Any:
        return None

    async def _zero(*_a: object, **_k: object) -> int:
        return 0

    async def _mancanti(_c: object) -> list[str]:
        return []

    async def _in_pausa() -> bool:
        return stato["paused"]

    async def _scegli() -> Any:
        eventi.append("scegli")
        cand = SimpleNamespace(id=1)
        return SimpleNamespace(chosen=cand, blocked={}, ranked=[cand])

    async def _dettaglio(_i: int) -> None:
        return None

    async def _prendi(_i: int, _r: str, _c: str) -> Any:
        return SimpleNamespace(id=1, nome="x", tentativo=1)

    async def _esegui_uno(_e: Any, _cfg: Any, *, runner: str) -> str:
        eventi.append("inizio")
        stato["paused"] = True  # l'operatore mette in pausa mentre la corsa gira
        await asyncio.sleep(0)
        eventi.append("fine")
        return "annullato"

    async def _memoria(_e: Any) -> None:
        return None

    dormite: list[float] = []

    async def _dorme(s: float) -> None:
        dormite.append(s)
        if len(dormite) == 3:
            raise _FineError

    import limen.cli.lab_campaign as campagna
    import limen.data.db as db
    import limen.data.migrate as migrate

    monkeypatch.setattr(db, "acquire", lambda: _Acq())
    monkeypatch.setattr(migrate, "migrazioni_mancanti", _mancanti)
    monkeypatch.setattr(repo, "completa_identita", _zero)
    monkeypatch.setattr(repo, "scegli", _scegli)
    monkeypatch.setattr(repo, "dettaglio", _dettaglio)
    monkeypatch.setattr(repo, "prendi", _prendi)
    monkeypatch.setattr(campagna, "advance_all", _niente)
    monkeypatch.setattr(cli_lab, "accoda_programma", _zero)
    monkeypatch.setattr(cli_lab, "_controlla_interrotti", _niente)
    monkeypatch.setattr(cli_lab, "_memoria_insufficiente", _memoria)
    monkeypatch.setattr(cli_lab, "esegui_uno", _esegui_uno)
    monkeypatch.setattr(lab_control, "is_paused", _in_pausa)
    monkeypatch.setattr(asyncio, "sleep", _dorme)

    cfg = SimpleNamespace(cartella="/tmp/x", intervallo_secondi=7)
    with pytest.raises(_FineError):
        await cli_lab._ciclo(cfg, "r", oggi=lambda: date(2026, 12, 8))  # type: ignore[arg-type]
    # La corsa partita prima della pausa è finita; poi la coda non è nemmeno guardata.
    assert eventi == ["scegli", "inizio", "fine"]


def _nomi(monkeypatch: pytest.MonkeyPatch, token: str) -> set[str]:
    monkeypatch.setenv("MCP_ADMIN_TOKEN", token)
    return {f.__name__ for f in lab_mcp.strumenti()}


SCRITTURA = {f.__name__ for f in lab_mcp.STRUMENTI_SCRITTURA}


def test_write_tools_disabled_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    assert {
        "lab_add",
        "lab_cancel",
        "lab_retry",
        "lab_decide",
        "lab_params_approve",
        "lab_params_rollback",
        "lab_pause",
        "lab_resume",
    } == SCRITTURA
    for vuoto in ("", "   "):
        assert not SCRITTURA & _nomi(monkeypatch, vuoto)
    assert _nomi(monkeypatch, "s3gr3to") >= SCRITTURA
    assert {f.__name__ for f in lab_mcp.STRUMENTI} <= _nomi(monkeypatch, "")


class _Registro(list[tuple[str, str, str, dict[str, Any]]]):
    def __init__(self) -> None:
        super().__init__()
        self.scritture: list[str] = []


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> _Registro:
    """Il registro delle azioni e le scritture, finti: niente database."""
    righe = _Registro()
    scritture = righe.scritture

    async def _record(actor: str, action: str, target: str, detail: Any) -> None:
        righe.append((actor, action, target, dict(detail)))

    async def _set(paused: bool, actor: str) -> None:
        scritture.append(f"pausa={paused}")

    async def _annulla(_i: int) -> bool:
        scritture.append("annulla")
        return True

    async def _riprova(_i: int) -> bool:
        scritture.append("riprova")
        return False

    async def _decide(_i: int, _d: str, _n: str, *, force: bool) -> Esito:
        scritture.append("decidi")
        return Esito(0, "Decisione registrata.")

    async def _approve(_i: int, _n: str) -> Esito:
        scritture.append("approve")
        return Esito(1, "Non è una proposta aperta.")

    async def _rollback(_h: str, _r: str) -> Esito:
        scritture.append("rollback")
        return Esito(0, "Rollback fatto.")

    async def _nomi_noti(nomi: list[str]) -> list[tuple[str, str]]:
        return []

    async def _aggiungi(nuova: repo.Nuova, *, force: bool) -> tuple[int | None, str | None]:
        scritture.append("aggiungi")
        return 41, None

    monkeypatch.setattr(lab_control, "record_action", _record)
    monkeypatch.setattr(lab_control, "set_paused", _set)
    monkeypatch.setattr(repo, "annulla", _annulla)
    monkeypatch.setattr(repo, "riprova", _riprova)
    monkeypatch.setattr(repo, "stati_dei_nomi", _nomi_noti)
    monkeypatch.setattr(lab_review, "decide_esito", _decide)
    monkeypatch.setattr(lab_params, "approve", _approve)
    monkeypatch.setattr(lab_params, "rollback", _rollback)
    monkeypatch.setattr(cli_lab, "aggiungi_se_nuova", _aggiungi)
    return righe


async def test_wrong_token_refused_same_message(
    monkeypatch: pytest.MonkeyPatch, registro: _Registro
) -> None:
    monkeypatch.setenv("MCP_ADMIN_TOKEN", "s3gr3to")
    chiamate: list[Any] = [
        lambda t: lab_mcp.lab_add(t, "x"),
        lambda t: lab_mcp.lab_cancel(t, 1),
        lambda t: lab_mcp.lab_retry(t, 1),
        lambda t: lab_mcp.lab_decide(t, 1, "GO"),
        lambda t: lab_mcp.lab_params_approve(t, 1, "ok"),
        lambda t: lab_mcp.lab_params_rollback(t, "landslide", "ok"),
        lambda t: lab_mcp.lab_pause(t),
        lambda t: lab_mcp.lab_resume(t),
    ]
    messaggi: set[str] = set()
    for chiama in chiamate:
        for token in ("", "sbagliato", "s3gr3to "):
            with pytest.raises(AdminAuthError) as exc:
                await chiama(token)
            messaggi.add(str(exc.value))
    # Anche con il token del server non impostato: lo stesso testo, e il token non si cita.
    monkeypatch.setenv("MCP_ADMIN_TOKEN", "")
    with pytest.raises(AdminAuthError) as exc:
        await lab_mcp.lab_pause("qualsiasi")
    messaggi.add(str(exc.value))
    assert messaggi == {lab_control.TOKEN_REFUSED}
    assert "sbagliato" not in lab_control.TOKEN_REFUSED
    assert registro == []
    assert registro.scritture == []


async def test_every_action_recorded(monkeypatch: pytest.MonkeyPatch, registro: _Registro) -> None:
    monkeypatch.setenv("MCP_ADMIN_TOKEN", "s3gr3to")
    t = "s3gr3to"
    await lab_mcp.lab_add(t, "misura", comando="backtest", aoi="it-liguria")
    await lab_mcp.lab_cancel(t, 5)
    await lab_mcp.lab_retry(t, 5)
    out = await lab_mcp.lab_decide(t, 5, "GO", "ok")
    assert out["ok"] is True
    refused = await lab_mcp.lab_params_approve(t, 3, "perché sì")
    assert refused["ok"] is False and refused["code"] == 1
    await lab_mcp.lab_params_rollback(t, "flood", "kill")
    await lab_mcp.lab_pause(t)
    await lab_mcp.lab_resume(t)

    azioni = [r[1] for r in registro]
    assert azioni == [
        "lab_add",
        "lab_cancel",
        "lab_retry",
        "lab_decide",
        "lab_params_approve",
        "lab_params_rollback",
        "lab_pause",
        "lab_resume",
    ]
    assert {r[0] for r in registro} == {"mcp"}
    # Anche l'azione rifiutata e quella che non ha fatto niente lasciano la riga, col suo esito.
    assert [r[3]["code"] for r in registro] == [0, 0, 1, 0, 1, 0, 0, 0]
    assert t not in repr(registro)


async def test_cli_actions_go_through_the_same_code_and_the_same_record(
    monkeypatch: pytest.MonkeyPatch, registro: _Registro
) -> None:
    monkeypatch.setattr(lab_azioni, "cli_actor", lambda: "cli:gz")
    actor = lab_azioni.cli_actor()
    await lab_azioni.pausa(actor)
    await lab_azioni.annulla(9, actor)
    await lab_azioni.riprendi(actor)
    assert [(r[0], r[1]) for r in registro] == [
        ("cli:gz", "lab_pause"),
        ("cli:gz", "lab_cancel"),
        ("cli:gz", "lab_resume"),
    ]
    assert registro.scritture == ["pausa=True", "annulla", "pausa=False"]


def test_cli_actor_falls_back_to_operator(monkeypatch: pytest.MonkeyPatch) -> None:
    import getpass

    def _manca() -> str:
        raise KeyError("uid")

    monkeypatch.setattr(getpass, "getuser", _manca)
    assert lab_azioni.cli_actor() == "cli:operator"


async def test_add_with_bad_parameters_is_refused_and_recorded(registro: _Registro) -> None:
    esito = await lab_azioni.aggiungi(nome="x", comando="non-esiste", actor="mcp")
    assert esito.code == 2
    assert [r[1] for r in registro] == ["lab_add"]
    assert registro.scritture == []


def test_check_token_is_constant_time_call(monkeypatch: pytest.MonkeyPatch) -> None:
    import hmac

    visti: list[tuple[bytes, bytes]] = []
    vero = hmac.compare_digest

    def _spia(a: Any, b: Any) -> bool:
        visti.append((a, b))
        return vero(a, b)

    monkeypatch.setenv("MCP_ADMIN_TOKEN", "abc")
    monkeypatch.setattr(hmac, "compare_digest", _spia)
    lab_control.check_token("abc")
    with pytest.raises(AdminAuthError):
        lab_control.check_token(None)
    assert len(visti) == 2
