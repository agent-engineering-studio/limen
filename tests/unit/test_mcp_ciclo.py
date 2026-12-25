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

_NUMERI = "Celle: 23214; high+: 12\n- c score=0.669 pioggia_mm=84.5 ore=36"
_FRASE = "Sul versante la pioggia di 84,5 mm pesa sul terreno già fragile e bagnato. "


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
        lambda: server.tool_text_save("sbagliato", "it-puglia", "landslide", "High", "testo"),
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
    monkeypatch.setattr("limen.agents.testi_regione.salva", vietato)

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
    script.write_text(f'while [ ! -e "{via}" ]; do sleep 0.05; done; echo "modo $1"; exit 1\n')
    monkeypatch.setattr(lavori, "SCRIPT", script)

    assert (await lavori.avvia("export"))["avviato"] == "export"
    assert lavori.stato()["export"]["in_corso"] is True
    assert lavori.stato()["export"]["riuscito"] is None
    assert "error" in await lavori.avvia("cycle")

    via.touch()
    esito = await _finito("export")
    assert esito["riuscito"] is False
    assert esito["ultime_righe"] == ["modo --prova"]

    await lavori.avvia("cycle")
    assert (await _finito("cycle"))["ultime_righe"] == ["modo --dati"]


async def test_nel_container_lo_dice(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(lavori, "SCRIPT", tmp_path / "non-c-e.sh")
    assert "container" in (await lavori.avvia("cycle"))["error"]
    assert lavori.stato() == {}


def test_un_testo_con_i_numeri_veri_passa() -> None:
    assert controlla(_testo(), "The 84.5 mm of rain weighs on the slope.", _NUMERI) == []
    assert controlla(_testo(), "", _NUMERI) == []


@pytest.mark.parametrize(
    ("testo", "inglese"),
    [
        (_testo("Sono caduti 91,3 mm di pioggia. "), ""),
        (_testo() + "\n\nFonti:\n- 91,3 mm", ""),
        ("Troppo corto.", ""),
        (_testo("È un'emergenza per la regione. "), ""),
        (_testo(), "The 91.3 mm of rain weighs on the slope."),
        (_testo(), _testo()),
    ],
    ids=["inventato", "nelle-fonti", "corto", "allarme", "inglese-diverso", "inglese-non-tradotto"],
)
def test_un_testo_che_non_torna_si_rifiuta(testo: str, inglese: str) -> None:
    assert controlla(testo, inglese, _NUMERI)
