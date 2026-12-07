"""Il broker delle proposte del planner (#870): niente passa senza le regole di Limen."""

from __future__ import annotations

from datetime import date

import pytest
from limen_agents.research import ExperimentRequest

from limen.core import lab_broker as lb
from limen.core.lab import valida

P = lb.policy()
TODAY = date(2026, 12, 7)
SEALED = date(2026, 11, 1)


def _req(**kw: object) -> ExperimentRequest:
    base: dict[str, object] = {
        "hazard": "landslide",
        "kind": "backtest",
        "region": "it-liguria",
        "start": date(2019, 1, 1),
        "end": date(2019, 12, 31),
        "parameters": {"LIMEN_BACKTEST_PLUVIOMETRI_KM": 10.0},
        "hypothesis": "h1",
        "evidence": ("esperimento:35",),
    }
    base.update(kw)
    return ExperimentRequest(**base)  # type: ignore[arg-type]  # argomenti di prova


def test_una_richiesta_valida_diventa_una_corsa_valida() -> None:
    run, motivi = lb.broker(_req(), today=TODAY, sealed_from=SEALED, p=P)
    assert motivi == [] and run is not None
    assert run.comando == "backtest"
    assert run.parametri["LIMEN_BACKTEST_PLUVIOMETRI_KM"] == "10"
    assert run.parametri["LIMEN_BACKTEST_AOI"] == "it-liguria"
    assert valida(run.comando, run.parametri, []) == run.parametri
    assert len(run.identita) == 64 and "h1" in run.nome


@pytest.mark.parametrize(
    ("kw", "motivo"),
    [
        ({"kind": "shell"}, "non ammesso"),
        ({"kind": "backtest-flood"}, "misura flood"),
        ({"region": "it-sicilia"}, "regione"),
        ({"start": date(2010, 1, 1), "end": date(2010, 6, 1)}, "inizio prima"),
        ({"start": date(2026, 10, 1), "end": date(2026, 11, 15)}, "sigillato"),
        ({"start": date(2026, 12, 1), "end": date(2026, 12, 20)}, "passato"),
        ({"start": date(2019, 1, 1), "end": date(2021, 1, 1)}, "finestra"),
        ({"start": date(2019, 6, 1), "end": date(2019, 1, 1)}, "prima della fine"),
        ({"parameters": {"LIMEN_BACKTEST_SFIDANTE": 1.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_CLIMA": 1.0}}, "non proponibile"),
        ({"parameters": {"LIMEN_BACKTEST_PLUVIOMETRI_KM": 2.5}}, "passo"),
        ({"parameters": {"LIMEN_BACKTEST_PLUVIOMETRI_KM": 999.0}}, "fuori da"),
    ],
)
def test_le_richieste_fuori_regola_sono_rifiutate(kw: dict[str, object], motivo: str) -> None:
    run, motivi = lb.broker(_req(**kw), today=TODAY, sealed_from=SEALED, p=P)
    assert run is None
    assert any(motivo in m for m in motivi), motivi


def test_lo_scope_dato_al_modello_esclude_il_sigillato() -> None:
    s = lb.scope_for("landslide", TODAY, SEALED, P)
    assert s.end == date(2026, 10, 31)
    assert s.holdout == (SEALED, date.max)
    assert s.kinds == frozenset({"backtest"})
    assert "LIMEN_BACKTEST_PLUVIOMETRI_KM" in s.parameters
    assert lb.scope_for("flood", TODAY, None, P).kinds == frozenset({"backtest-flood"})
