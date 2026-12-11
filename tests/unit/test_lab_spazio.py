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
    "extra",
    [
        {"LIMEN_BACKTEST_SORGENTI": "franeitalia"},
        {"LIMEN_BACKTEST_SORGENTI": "IR,NR"},
        {"LIMEN_BACKTEST_SORGENTI": ""},
        {"LIMEN_BACKTEST_PRECISIONE": "p1"},
        {"LIMEN_BACKTEST_DURATE": "48, 72"},
        {"LIMEN_BACKTEST_PIOGGIA": "radar"},
        {"LIMEN_BACKTEST_RAIN_MODEL": ""},
        {"LIMEN_BACKTEST_CANCELLO_INNESCO": ""},
    ],
)
def test_i_valori_che_i_comandi_accettano_passano(extra: dict[str, str]) -> None:
    assert sp.controlla("backtest", {**BASE, **extra}) == []


def test_numeri_interi_come_li_legge_il_comando() -> None:
    base = {"LIMEN_TUNE_SERIES": "/var/lib/limen/reports/x.csv.gz"}
    assert sp.controlla("tune-alert-rule", {**base, "LIMEN_TUNE_BUDGET": "60"}) == []
    for bad in ("60.0", "1e2"):
        assert sp.controlla("tune-alert-rule", {**base, "LIMEN_TUNE_BUDGET": bad})


def test_le_date_degli_incendi_sono_solo_date_e_la_fine_e_inclusa() -> None:
    base = {"LIMEN_BACKTEST_WILDFIRE_AOI": "it-liguria"}
    giorno = {
        "LIMEN_BACKTEST_WILDFIRE_START": "2025-07-01",
        "LIMEN_BACKTEST_WILDFIRE_END": "2025-07-01",
    }
    assert sp.controlla("backtest-wildfire", {**base, **giorno}) == []
    ora = {**giorno, "LIMEN_BACKTEST_WILDFIRE_START": "2025-07-01T00:00Z"}
    assert any("AAAA-MM-GG" in e for e in sp.controlla("backtest-wildfire", {**base, **ora}))


def test_percorsi_sotto_data_root_e_ogni_parte_di_una_lista(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATA_ROOT", "/opt/limen")
    ok = {"LIMEN_BENCHMARK_SERIE": "/opt/limen/serie/a.csv.gz,/var/lib/limen/reports/b.csv.gz"}
    assert sp.controlla("benchmark", ok) == []
    bad = {"LIMEN_BENCHMARK_SERIE": "/var/lib/limen/reports/a.csv.gz,/etc/x"}
    assert sp.controlla("benchmark", bad)
    monkeypatch.delenv("DATA_ROOT")
    monkeypatch.delenv("LIMEN_DATA_ROOT", raising=False)
    assert sp.controlla("benchmark", {"LIMEN_BENCHMARK_SERIE": "/opt/limen/a.csv.gz"})


def test_ogni_variabile_letta_dai_comandi_e_nello_spazio() -> None:
    """Una variabile nuova in un comando del laboratorio senza la sua riga nello
    spazio verrebbe rifiutata a ogni corsa: questo test lo dice prima."""
    import re
    from pathlib import Path

    import limen.cli as cli_pkg

    moduli = {
        "backtest": ["backtest.py"],
        "backtest-flood": ["backtest_flood.py"],
        "backtest-wildfire": ["backtest_wildfire.py"],
        "benchmark": ["benchmark.py"],
        "failure-report": ["failure_report.py"],
        "tune-alert-rule": ["tune_alert_rule.py"],
        "prospective-shadow": ["prospective_shadow.py"],
        "active-health": ["active_health.py"],
        "shadow-report": ["shadow_report.py"],
        "susceptibility-lab": ["susceptibility_lab.py"],
        "verifications-report": ["verifiche_report.py"],
        "weather-skill": ["weather_skill.py"],
        "eo-quality-report": ["eo_quality_report.py"],
        "susceptibility-validate": ["susceptibility_validate.py"],
        "glofas-skill": ["glofas_skill.py"],
        "glofas-canary": ["glofas_canary.py"],
        "source-canary": ["source_canary.py"],
        "production-check": ["production_check.py"],
        "planner-report": ["planner_report.py"],
    }
    from limen.core.lab import COMANDI

    radice = Path(cli_pkg.__file__).parent
    for comando, files in moduli.items():
        prefissi = COMANDI[comando].prefissi
        letti: set[str] = set()
        for f in files:
            testo = (radice / f).read_text(encoding="utf-8")
            letti |= set(re.findall(r'"(LIMEN_[A-Z0-9_]+)"', testo))
        propri = {v for v in letti if v.startswith(prefissi)}
        propri -= set(COMANDI[comando].vietate)
        propri -= set(prefissi)
        assert propri <= set(sp.space().commands[comando].variables), (
            comando,
            sorted(propri - set(sp.space().commands[comando].variables)),
        )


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
    assert sp.controlla("truth-catalog", {}) == []
    assert sp.controlla("truth-catalog", {"LIMEN_X": "1"})


def test_valida_applica_lo_spazio() -> None:
    with pytest.raises(ParametriNonValidiError, match="fuori da"):
        valida("backtest", {**BASE, "LIMEN_BACKTEST_PLUVIOMETRI_KM": "80"}, [])


def test_il_planner_vede_solo_numeri() -> None:
    bounds = sp.planner_bounds("backtest")
    assert bounds == {"LIMEN_BACKTEST_RAIN_NODE_DEG": (0.1, 0.5)}
    assert "LIMEN_BACKTEST_CLIMA" not in bounds and "LIMEN_BACKTEST_AOI" not in bounds
    assert sp.planner_bounds("truth-catalog") == {}


def test_lo_schema_rifiuta_percorsi_e_pattern_al_planner() -> None:
    with pytest.raises(ValueError):
        sp.PathVar(type="path", roots=("/var/lib/limen/",), planner=True)
    with pytest.raises(ValueError):
        sp.PatternVar(type="pattern", regex="^x$", planner=True)
    with pytest.raises(ValueError):
        sp.NumberVar(type="float", low=1.0, high=0.0)


def test_dopo_solo_dove_ammesso_e_solo_un_nome_di_file() -> None:
    """#871: un ingresso letto dai prerequisiti, non un percorso libero."""
    from limen.core.lab_spazio import controlla

    assert controlla("benchmark", {"LIMEN_BENCHMARK_SERIE": "dopo:serie_*_V1.csv.gz"}) == []
    assert controlla("benchmark", {"LIMEN_BENCHMARK_SERIE": "dopo:../x/*.csv"})
    assert controlla("benchmark", {"LIMEN_BENCHMARK_SERIE": "dopo:a/b.csv"})


def test_dopo_senza_prerequisiti_si_rifiuta() -> None:
    from pydantic import ValidationError

    from limen.core.lab import Corsa

    with pytest.raises(ValidationError, match="senza corse in `dopo`"):
        Corsa(
            nome="b",
            comando="benchmark",
            parametri={"LIMEN_BENCHMARK_SERIE": "dopo:s_*.csv.gz"},
        )
