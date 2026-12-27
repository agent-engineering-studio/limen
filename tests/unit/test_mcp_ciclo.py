"""Gli strumenti MCP del ciclo e dei testi: token, lavori in sottofondo, controllo dei numeri."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from limen.agents.testi_regione import controlla
from limen.mcp import lavori, server
from limen.mcp.tools import ADMIN_TOKEN_ENV

_NUMERI = (
    "Aoi: it-liguria\nModel: v1.1\nCelle: 23214; high+: 12\n"
    "- it-liguria|12|140 score=0.669 pioggia_evento_mm=84 durata_evento_h=36"
)
_PIOGGIA = [{"cumulated_mm": 84.0, "duration_h": 36.0}]
_FRASE = "Sul versante la pioggia di 84 mm in 36 ore pesa sul terreno già fragile e bagnato. "


def _testo(frase: str = _FRASE) -> str:
    return frase + "Il terreno resta da guardare con attenzione anche oggi. " * 28


@pytest.fixture(autouse=True)
def _pulito(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(lavori, "_lavori", {})
    yield


@pytest.mark.parametrize("token_del_server", [None, "giusto"])
@pytest.mark.parametrize(
    "chiama",
    [
        lambda: server.tool_cycle_start("sbagliato"),
        lambda: server.tool_export("sbagliato"),
        lambda: server.tool_satellite_images_start(
            "sbagliato", "012141", "wildfire", "2026-12-25T12:00+01:00"
        ),
        lambda: server.tool_satellite_start(
            "sbagliato", "039008", "flood", "2026-12-25T12:00+01:00"
        ),
        lambda: server.tool_text_save("sbagliato", "it-puglia", "landslide", "High", "testo"),
        lambda: server.tool_event_record("sbagliato", "s", "landslide", {}, []),
        lambda: server.tool_bulletin_archive("sbagliato"),
    ],
)
async def test_senza_token_non_parte_e_non_scrive_niente(
    monkeypatch: pytest.MonkeyPatch,
    chiama: Callable[[], Awaitable[dict[str, Any]]],
    token_del_server: str | None,
) -> None:
    if token_del_server is None:
        monkeypatch.delenv(ADMIN_TOKEN_ENV, raising=False)
    else:
        monkeypatch.setenv(ADMIN_TOKEN_ENV, token_del_server)

    async def vietato(*_: object, **__: object) -> None:
        raise AssertionError("non doveva arrivare fin qui")

    monkeypatch.setattr("limen.mcp.lavori.avvia", vietato)
    monkeypatch.setattr("limen.mcp.lavori.avvia_limen", vietato)
    monkeypatch.setattr("limen.agents.testi_regione.salva", vietato)
    monkeypatch.setattr("limen.cli.registra_verifica.registra_evento", vietato)
    monkeypatch.setattr("limen.cli.dpc_bollettini.importa_archivio", vietato)

    assert set(await chiama()) == {"error"}


async def _finito(nome: str) -> dict[str, Any]:
    await asyncio.wait_for(lavori._lavori[nome].processo.wait(), 10)
    esito: dict[str, Any] = lavori.stato()[nome]
    return esito


async def test_il_lavoro_parte_in_sottofondo_e_l_esito_si_legge_dopo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = tmp_path / "scripts" / "refresh.sh"
    script.parent.mkdir()
    via = tmp_path / "via"
    script.write_text(
        f'while [ ! -e "{via}" ]; do sleep 0.05; done; '
        'echo "[refresh] modo $1, vedi /Volumes/X/a.log"; echo "/Users/x"; exit 1\n'
    )
    monkeypatch.setattr(lavori, "SCRIPT", script)

    assert (await lavori.avvia("export"))["avviato"] == "export"
    assert lavori.stato()["export"]["in_corso"] is True
    assert lavori.stato()["export"]["riuscito"] is None
    assert "error" in await lavori.avvia("cycle")

    via.touch()
    esito = await _finito("export")
    assert esito["riuscito"] is False
    assert esito["ultime_righe"] == ["[refresh] modo --prova, vedi …"]

    await lavori.avvia("cycle")
    assert (await _finito("cycle"))["ultime_righe"] == ["[refresh] modo --dati, vedi …"]


async def test_nel_container_lo_script_e_quello_dell_immagine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = tmp_path / "app" / "scripts" / "refresh.sh"
    script.parent.mkdir(parents=True)
    script.write_text('echo "[refresh] modo $1"\n')
    monkeypatch.setattr(lavori, "SCRIPT", tmp_path / "non-c-e.sh")
    monkeypatch.setattr(lavori, "SCRIPT_IMMAGINE", script)

    assert (await lavori.avvia("cycle"))["avviato"] == "cycle"
    assert (await _finito("cycle"))["ultime_righe"] == ["[refresh] modo --dati"]


async def test_senza_script_lo_dice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lavori, "SCRIPT", tmp_path / "non-c-e.sh")
    monkeypatch.setattr(lavori, "SCRIPT_IMMAGINE", tmp_path / "neanche-questo.sh")
    assert "container" in (await lavori.avvia("cycle"))["error"]
    assert lavori.stato() == {}


def _inglese(frase: str = "The 84 mm of rain in 36 hours weighs on the slope. ") -> str:
    return frase + "The ground still deserves attention today as well. " * 28


def _motivi(testo: str, inglese: str = "") -> list[str]:
    return controlla(testo, inglese, _NUMERI, pioggia=_PIOGGIA)


def test_un_testo_con_i_numeri_veri_passa() -> None:
    assert _motivi(_testo(), _inglese()) == []
    assert _motivi(_testo()) == []


@pytest.mark.parametrize(
    "frase",
    [
        "Sono caduti 91,3 mm di pioggia. ",
        "Sono caduti 90 mm di pioggia. ",
        "Ha piovuto per 48 ore. ",
        "Sono caduti 140 mm di pioggia. ",
        "Sono caduti 36 mm di pioggia. ",
        "Sono caduti cento millimetri. ",
        "Piove da tre ore. ",
        "È un'emergenza per la regione. ",
        "Non c'è alcun pericolo. ",
        "Si può stare tranquilli. ",
        "Scrivete a info@example.it per saperne di più. ",
        "Leggete https://example.it/allerta per saperne di più. ",
    ],
)
def test_una_frase_che_non_torna_fa_rifiutare_il_testo(frase: str) -> None:
    assert _motivi(_testo(frase))


def test_numeri_nascosti_nelle_fonti_e_testo_corto() -> None:
    assert _motivi(_testo() + "\n\nFonti:\n- 91,3 mm")
    assert _motivi("Troppo corto.")


def test_fuori_dalle_frane_i_numeri_fissi_e_gli_id_non_passano() -> None:
    for numero in ("90", "140", "1,1"):
        assert controlla(_testo(f"Il valore è {numero}. "), "", _NUMERI)
    assert controlla(_testo("Nelle prossime 72 ore. "), "", "pioggia_prevista_72h_mm=30") == []


@pytest.mark.parametrize(
    "inglese",
    [
        "ok",
        _testo(),
        _inglese("The 91.3 mm of rain in 36 hours. "),
        '{"testo": "' + _inglese() + '"}',
        _inglese() + "\n- a list",
        _inglese() + "This is an emergency.",
        _inglese() + "There is no danger.",
        _inglese() + "A hundred towns.",
        _inglese() + "See www.example.com.",
    ],
)
def test_una_versione_inglese_che_non_torna_si_rifiuta(inglese: str) -> None:
    assert _motivi(_testo(), inglese)
