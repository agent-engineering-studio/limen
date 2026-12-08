"""Il broker delle proposte del planner (#870): niente passa senza le regole di Limen."""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import date

import pytest
from limen_agents.research import ExperimentRequest

from limen.cli import backtest_wildfire
from limen.core import lab_broker as lb
from limen.core.lab import exposure_window, valida

P = lb.policy()
TODAY = date(2026, 12, 7)
SEALED = date(2026, 11, 1)


def _req(
    *,
    hazard: str = "landslide",
    kind: str = "backtest",
    region: str = "it-liguria",
    start: date = date(2019, 1, 1),
    end: date = date(2019, 12, 31),
    parameters: Mapping[str, float] | None = None,
) -> ExperimentRequest:
    return ExperimentRequest(
        hazard,
        kind,
        region,
        start,
        end,
        dict(parameters if parameters is not None else {"LIMEN_BACKTEST_RAIN_NODE_DEG": 0.2}),
        "h1",
        ("esperimento:35",),
    )


def test_una_richiesta_valida_diventa_una_corsa_valida() -> None:
    run, motivi = lb.broker(_req(), today=TODAY, sealed_from=SEALED, p=P)
    assert motivi == [] and run is not None
    assert run.comando == "backtest"
    assert run.parametri["LIMEN_BACKTEST_RAIN_NODE_DEG"] == "0.2"
    assert run.parametri["LIMEN_BACKTEST_AOI"] == "it-liguria"
    assert valida(run.comando, run.parametri, []) == run.parametri
    assert len(run.identita) == 64 and "h1" in run.nome


def test_incendi_con_date_che_il_comando_legge(monkeypatch: pytest.MonkeyPatch) -> None:
    run, motivi = lb.broker(
        _req(
            hazard="wildfire",
            kind="backtest-wildfire",
            start=date(2024, 6, 1),
            end=date(2024, 9, 30),
            parameters={"LIMEN_BACKTEST_WILDFIRE_CANCELLO": 0.3},
        ),
        today=TODAY,
        sealed_from=SEALED,
        p=P,
    )
    assert motivi == [] and run is not None
    for var in ("LIMEN_BACKTEST_WILDFIRE_START", "LIMEN_BACKTEST_WILDFIRE_END"):
        monkeypatch.setenv(var, run.parametri[var])
    # Il parser del comando stesso: una data-ora lo farebbe ripartire dal default.
    assert backtest_wildfire._parse_date("LIMEN_BACKTEST_WILDFIRE_START", TODAY) == date(2024, 6, 1)
    assert backtest_wildfire._parse_date("LIMEN_BACKTEST_WILDFIRE_END", TODAY) == date(2024, 9, 30)
    finestra = exposure_window(run.comando, run.parametri, [], TODAY)
    assert (finestra.starts_on, finestra.ends_on) == (date(2024, 6, 1), date(2024, 9, 30))
    monkeypatch.setenv("LIMEN_BACKTEST_WILDFIRE_START", "2024-06-01T00:00Z")
    with pytest.raises(ValueError):
        backtest_wildfire._parse_date("LIMEN_BACKTEST_WILDFIRE_START", TODAY)
    assert os.environ["LIMEN_BACKTEST_WILDFIRE_END"] == "2024-09-30"


def test_alluvioni_con_le_variabili_obbligatorie() -> None:
    run, motivi = lb.broker(
        _req(
            hazard="flood",
            kind="backtest-flood",
            region="it-emilia-romagna",
            start=date(2024, 4, 1),
            end=date(2024, 10, 31),
            parameters={"LIMEN_BACKTEST_FLOOD_NODE_DEG": 0.2},
        ),
        today=TODAY,
        sealed_from=SEALED,
        p=P,
    )
    assert motivi == [] and run is not None
    assert run.parametri["LIMEN_BACKTEST_FLOOD_PORTATE"] == "ewds"
    assert run.parametri["LIMEN_BACKTEST_FLOOD_MODE"] == "observed"


def test_un_giorno_solo_va_bene() -> None:
    run, _ = lb.broker(
        _req(start=date(2019, 5, 1), end=date(2019, 5, 1)), today=TODAY, sealed_from=SEALED, p=P
    )
    assert run is not None


@pytest.mark.parametrize(
    ("kw", "motivo"),
    [
        ({"kind": "shell"}, "non ammesso"),
        ({"kind": "backtest-flood"}, "misura flood"),
        ({"region": "it-sicilia"}, "regione"),
        ({"start": date(2010, 1, 1), "end": date(2010, 6, 1)}, "inizio prima"),
        ({"start": date(2026, 10, 1), "end": date(2026, 11, 15)}, "sigillato"),
        ({"start": date(2026, 10, 1), "end": date(2026, 10, 31)}, "sigillato"),
        ({"start": date(2026, 12, 1), "end": date(2026, 12, 20)}, "passato"),
        ({"start": date(2019, 1, 1), "end": date(2021, 1, 1)}, "finestra"),
        ({"start": date(2019, 6, 1), "end": date(2019, 1, 1)}, "prima della fine"),
        ({"parameters": {"LIMEN_BACKTEST_CHALLENGER": 1.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_CLIMA": 1.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_LEAD_MAX_HOURS": 240.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_PLUVIOMETRI_KM": 10.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_RAIN_NODE_DEG": 0.05}}, "fuori da"),
        ({"parameters": {"LIMEN_BACKTEST_RAIN_NODE_DEG": 0.12}}, "passo"),
    ],
)
def test_le_richieste_fuori_regola_sono_rifiutate(kw: dict[str, object], motivo: str) -> None:
    run, motivi = lb.broker(_req(**kw), today=TODAY, sealed_from=SEALED, p=P)  # type: ignore[arg-type]  # parametri del test, tipi misti (#870)
    assert run is None
    assert any(motivo in m for m in motivi), motivi


def test_lo_scope_dato_al_modello_esclude_il_sigillato_con_un_giorno_di_margine() -> None:
    s = lb.scope_for("landslide", TODAY, SEALED, P)
    assert s.end == date(2026, 10, 30)
    assert s.holdout == (SEALED, date.max)
    assert s.kinds == frozenset({"backtest"})
    assert set(s.parameters) == {"LIMEN_BACKTEST_RAIN_NODE_DEG"}
    assert lb.scope_for("flood", TODAY, None, P).kinds == frozenset({"backtest-flood"})
