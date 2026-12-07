"""Lo spazio tipizzato dei parametri del laboratorio (#870)."""

from __future__ import annotations

import pytest

from limen.core import lab_spazio as sp
from limen.core.lab import ParametriNonValidiError, programma, valida

BASE = {
    "LIMEN_BACKTEST_AOI": "it-liguria",
    "LIMEN_BACKTEST_START": "2019-01-01T00:00Z",
    "LIMEN_BACKTEST_END": "2019-12-24T23:00Z",
}


def test_lo_spazio_e_il_programma_si_caricano() -> None:
    assert sp.space().version == 1
    assert programma().issue
    assert len(sp.space_sha256()) == 64


def test_una_corsa_valida_passa() -> None:
    assert sp.controlla("backtest", {**BASE, "LIMEN_BACKTEST_PLUVIOMETRI_KM": "5"}) == []


@pytest.mark.parametrize(
    ("extra", "motivo"),
    [
        ({"LIMEN_BACKTEST_INVENTATA": "1"}, "non è nello spazio"),
        ({"LIMEN_BACKTEST_PLUVIOMETRI_KM": "80"}, "fuori da"),
        ({"LIMEN_BACKTEST_PLUVIOMETRI_KM": "2.5"}, "passo"),
        ({"LIMEN_BACKTEST_PLUVIOMETRI_KM": "nan"}, "finito"),
        ({"LIMEN_BACKTEST_PLUVIOMETRI_KM": "inf"}, "finito"),
        ({"LIMEN_BACKTEST_PLUVIOMETRI_KM": "tanti"}, "numero"),
        ({"LIMEN_BACKTEST_ANTECEDENT": "tutto"}, "ammessi"),
        ({"LIMEN_BACKTEST_AOI": "liguria; rm -rf /"}, "regione"),
        ({"LIMEN_BACKTEST_START": "ieri"}, "data"),
        ({"LIMEN_BACKTEST_CLIMA": "/var/lib/limen/../../etc/passwd"}, "percorso"),
        ({"LIMEN_BACKTEST_CLIMA": "/etc/passwd"}, "percorso"),
        ({"LIMEN_BACKTEST_SOGLIA_SISMICA": "0.5;1"}, "formato"),
    ],
)
def test_valori_fuori_spazio(extra: dict[str, str], motivo: str) -> None:
    errori = sp.controlla("backtest", {**BASE, **extra})
    assert errori and any(motivo in e for e in errori), errori


def test_le_dipendenze_fra_variabili() -> None:
    rovesciata = {**BASE, "LIMEN_BACKTEST_START": "2020-01-01T00:00Z"}
    assert any("prima di" in e for e in sp.controlla("backtest", rovesciata))
    nodo = {**BASE, "LIMEN_BACKTEST_API_RIFERIMENTO": "nodo"}
    assert any("serve LIMEN_BACKTEST_CLIMA" in e for e in sp.controlla("backtest", nodo))
    neutro_radar = {
        **BASE,
        "LIMEN_BACKTEST_ANTECEDENT": "neutro",
        "LIMEN_BACKTEST_PIOGGIA": "radar",
        "LIMEN_BACKTEST_RADAR_ZARR": "/var/lib/limen/dati/radar",
    }
    assert any("neutro" in e for e in sp.controlla("backtest", neutro_radar))
    assert sp.controlla("backtest", {**BASE, "LIMEN_BACKTEST_ANTECEDENT": "neutro"}) == []


def test_un_comando_senza_spazio_non_accetta_variabili() -> None:
    assert sp.controlla("catalogo-verita", {}) == []
    assert sp.controlla("catalogo-verita", {"LIMEN_X": "1"})


def test_valida_applica_lo_spazio() -> None:
    with pytest.raises(ParametriNonValidiError, match="fuori da"):
        valida("backtest", {**BASE, "LIMEN_BACKTEST_PLUVIOMETRI_KM": "80"}, [])


def test_il_planner_vede_solo_numeri() -> None:
    bounds = sp.planner_bounds("backtest")
    assert bounds["LIMEN_BACKTEST_PLUVIOMETRI_KM"] == (1.0, 25.0)
    assert "LIMEN_BACKTEST_CLIMA" not in bounds and "LIMEN_BACKTEST_AOI" not in bounds
    assert sp.planner_bounds("catalogo-verita") == {}


def test_lo_schema_rifiuta_percorsi_e_pattern_al_planner() -> None:
    with pytest.raises(ValueError):
        sp.PathVar(type="path", roots=("/var/lib/limen/",), planner=True)
    with pytest.raises(ValueError):
        sp.PatternVar(type="pattern", regex="^x$", planner=True)
    with pytest.raises(ValueError):
        sp.NumberVar(type="float", low=1.0, high=0.0)
