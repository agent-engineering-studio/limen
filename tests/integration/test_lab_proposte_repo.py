"""Dalle proposte del planner alla coda, contro un PostgreSQL vero (#870, migr. 113)."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from limen_agents.research import (
    Evidence,
    ExperimentRequest,
    Hypothesis,
    ResearchOutcome,
    ResearchPlan,
)

from limen.cli import lab_proposte
from limen.data.repos import esperimenti_repo
from limen.data.repos import lab_proposte_repo as repo

pytestmark = pytest.mark.integration

TODAY = date(2026, 12, 7)
SEALED = date(2026, 11, 1)


def _req(
    region: str = "it-liguria",
    deg: float = 0.2,
    start: date = date(2019, 1, 1),
    end: date = date(2019, 12, 31),
) -> ExperimentRequest:
    return ExperimentRequest(
        "landslide",
        "backtest",
        region,
        start,
        end,
        {"LIMEN_BACKTEST_RAIN_NODE_DEG": deg},
        "h1",
        ("esperimento:35",),
    )


def _outcome(*reqs: ExperimentRequest) -> ResearchOutcome:
    h = Hypothesis(
        "h1",
        "Più pluviometri vicini anticipano le frane",
        "la pioggia locale",
        "la recall con anticipo non sale",
        (Evidence("esperimento:35", "recall 17,7 %"),),
    )
    return ResearchOutcome(ResearchPlan((h,), ()), reqs, "one_call", 1, False)


async def _submit(*reqs: ExperimentRequest) -> lab_proposte.SubmitReport:
    return await lab_proposte.submit(
        _outcome(*reqs), hazard="landslide", today=TODAY, sealed_from=SEALED, modello="prova"
    )


async def test_propose_only_registra_e_non_mette_in_coda(reset_db: None, pg_pool: object) -> None:
    rep = await _submit(_req(), _req(region="it-sicilia"))
    assert len(rep.registered) == 1 and rep.enqueued == []
    assert len(rep.rejected) == 1 and "regione" in rep.rejected[0][1][0]
    assert await esperimenti_repo.lista() == []
    stati = sorted(p.stato for p in await repo.lista())
    assert stati == ["proposta", "rifiutata"]
    [aperta] = [p for p in await repo.lista() if p.stato == "proposta"]
    assert aperta.ipotesi["falsified_if"] == "la recall con anticipo non sale"
    assert aperta.prove == ("esperimento:35",)


async def test_doppioni_e_accettazione_una_volta_sola(reset_db: None, pg_pool: object) -> None:
    rep = await _submit(_req())
    again = await _submit(_req())
    assert again.registered == [] and again.duplicates
    pid = rep.registered[0]
    a, b = await asyncio.gather(
        repo.accetta(pid, da="op", priorita=-5), repo.accetta(pid, da="op", priorita=-5)
    )
    assert sorted([a is None, b is None]) == [False, True]
    [e] = await esperimenti_repo.lista()
    assert e.priorita == -5 and e.parametri["LIMEN_BACKTEST_RAIN_NODE_DEG"] == "0.2"
    assert "Falsificata se" in e.descrizione
    after = await _submit(_req())
    assert after.registered == [] and "esperimento" in after.duplicates[0]


async def test_con_l_interruttore_entra_in_coda_entro_il_tetto(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lab_proposte, "enqueue_enabled", lambda: True)
    reqs = [_req(deg=d) for d in (0.1, 0.15, 0.2, 0.25, 0.3)]
    rep = await _submit(*reqs)
    assert len(rep.registered) == 5
    assert len(rep.enqueued) == 3
    assert len(await esperimenti_repo.lista()) == 3


async def test_il_tetto_giornaliero_delle_proposte(reset_db: None, pg_pool: object) -> None:
    reqs = [_req(deg=0.1, start=date(2019, 1, k)) for k in range(1, 13)]
    rep = await _submit(*reqs)
    assert len(rep.registered) == 10 and rep.over_budget == 2


async def test_rifiuto_dell_operatore(reset_db: None, pg_pool: object) -> None:
    rep = await _submit(_req())
    assert await repo.rifiuta(rep.registered[0], da="op", motivo="non serve")
    assert not await repo.rifiuta(rep.registered[0], da="op", motivo="due volte")
    assert await repo.accetta(rep.registered[0], da="op", priorita=-5) is None
    again = await _submit(_req())
    assert again.registered == [] and "rifiutata" in again.duplicates[0]


async def test_l_accettazione_ricontrolla_il_periodo_sigillato(
    reset_db: None, pg_pool: object
) -> None:
    """Il sigillato delle frane della migrazione 109 parte il 7/12/2026: una
    proposta registrata quando non c'era, su quella finestra, va rifiutata."""
    rep = await lab_proposte.submit(
        _outcome(_req(start=date(2026, 6, 1), end=date(2026, 12, 10))),
        hazard="landslide",
        today=date(2026, 12, 20),
        sealed_from=None,
        modello="prova",
    )
    [pid] = rep.registered
    eid, messaggio = await lab_proposte.accept(pid, da="op", today=date(2026, 12, 20))
    assert eid is None and "sigillato" in messaggio
    [p] = await repo.lista()
    assert p.stato == "rifiutata" and any("sigillato" in m for m in p.motivi)
    assert await esperimenti_repo.lista() == []
