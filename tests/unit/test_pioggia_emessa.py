"""La pioggia come fu prevista, per il backtest delle frane (#345, C9)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from limen.cli import pioggia_emessa as pe

INIZIO = datetime(2024, 10, 15, 0, tzinfo=UTC)
FINE = INIZIO + timedelta(hours=3)


def _punto(**variabili: list[float | None]) -> dict[str, Any]:
    ore = [(INIZIO + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(4)]
    return {"hourly": {"time": ore, **variabili}}


def test_i_nodi_vicini_finiscono_sullo_stesso_punto_del_modello() -> None:
    """A 0,1° tre nodi cadono nella stessa cella di IFS: una sola richiesta."""
    unici, indice = pe.nodi_ifs([(8.9, 44.4), (9.0, 44.5), (9.3, 44.4)])
    assert unici == [(9.0, 44.5), (9.25, 44.5)]
    assert indice == [0, 0, 1]


@pytest.mark.parametrize(
    ("anticipo", "atteso"),
    [(24, 1.0), (48, 2.0), (72, 3.0)],
)
def test_l_anticipo_sceglie_la_previsione_di_quanti_giorni_prima(
    anticipo: int, atteso: float
) -> None:
    risposta = [
        _punto(
            precipitation=[1.0] * 4,
            precipitation_previous_day1=[2.0] * 4,
            precipitation_previous_day2=[3.0] * 4,
        )
    ]
    ore = pe.pioggia_per_ora(risposta, [0, 0], anticipo=anticipo, inizio=INIZIO, fine=FINE)
    assert set(ore) == {INIZIO + timedelta(hours=h) for h in range(4)}
    assert ore[INIZIO] == [atteso, atteso]


def test_troppe_ore_mancanti_non_passano_per_pioggia_emessa() -> None:
    """Un'ora senza previsione resterebbe della rianalisi: oltre la quota il
    report direbbe «emessa» misurando ERA5."""
    risposta = [_punto(precipitation=[1.0, None, None, 1.0])]
    with pytest.raises(pe.PioggiaEmessaError):
        pe.pioggia_per_ora(risposta, [0], anticipo=24, inizio=INIZIO, fine=FINE)


def test_prima_dell_archivio_non_si_misura() -> None:
    with pytest.raises(pe.PioggiaEmessaError):
        pe.controlla_finestra(datetime(2024, 2, 1, tzinfo=UTC))
    pe.controlla_finestra(datetime(2024, 2, 3, tzinfo=UTC))


async def test_la_cache_e_per_nodo_e_si_richiedono_solo_i_mancanti(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Un 429 su un nodo non butta via gli altri: la corsa dopo chiede solo
    quello che manca, e le tre varianti di anticipo non pagano di nuovo."""
    chieste: list[list[tuple[float, float]]] = []
    pieno = _punto(precipitation=[0.0] * 4)

    async def _scarica(nodi: list[tuple[float, float]], *_: Any) -> list[dict[str, Any]]:
        chieste.append(list(nodi))
        return [pieno, {}] if len(chieste) == 1 else [pieno]

    monkeypatch.setattr(pe, "_scarica", _scarica)
    nodi = [(9.0, 44.5), (9.25, 44.5)]
    prima = await pe.serie_emesse(nodi, INIZIO, FINE, modello="m", cartella=tmp_path)
    assert prima == [pieno, {}]
    seconda = await pe.serie_emesse(nodi, INIZIO, FINE, modello="m", cartella=tmp_path)
    assert seconda == [pieno, pieno]
    assert await pe.serie_emesse(nodi, INIZIO, FINE, modello="m", cartella=tmp_path) == seconda
    assert chieste == [nodi, [(9.25, 44.5)]]
