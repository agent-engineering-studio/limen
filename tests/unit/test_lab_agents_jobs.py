"""I job con un modello, nel servizio `lab-agents` (Task 5)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from limen.api.jobs import briefing_enrichment as be
from limen.api.jobs.ids import (
    JOB_BRIEFING_ENRICHMENT,
    JOB_FEDELTA_RACCONTI,
    JOB_LAB_PLANNER,
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.config.settings import Settings
from limen.core.models.hazard import HazardType
from limen.data.repos import spiegazioni_repo
from limen.lab_agents import jobs


class _Scheduler:
    def __init__(self) -> None:
        self.ids: list[str] = []
        self.triggers: dict[str, Any] = {}

    async def add_schedule(self, _fn: Any, **kw: Any) -> None:
        self.ids.append(kw["id"])
        self.triggers[kw["id"]] = kw["trigger"]


async def test_lab_agents_registers_ai_jobs() -> None:
    scheduler = _Scheduler()
    deps: Any = SimpleNamespace(settings=Settings())
    registered = await jobs.register_ai_jobs(scheduler, deps)  # type: ignore[arg-type]
    assert registered == scheduler.ids
    assert set(registered) == {
        JOB_BRIEFING_ENRICHMENT,
        JOB_FEDELTA_RACCONTI,
        JOB_RACCOLTA_EVENTI,
        JOB_QUALITA_DATI,
        JOB_LAB_PLANNER,
    }
    # Gli id di oggi non cambiano: la storia in `job_runs` continua.
    assert JOB_BRIEFING_ENRICHMENT == "limen-briefing-enrichment"
    assert JOB_FEDELTA_RACCONTI == "limen-fedelta-racconti"
    assert JOB_RACCOLTA_EVENTI == "limen-raccolta-eventi"
    assert JOB_QUALITA_DATI == "limen-qualita-dati"
    assert JOB_LAB_PLANNER == "limen-lab-planner"


async def test_planner_allowed_for_lab_role(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con `limen_lab` che scrive `spesa_llm` (125) il ruolo non è più un motivo di rifiuto."""
    import limen.config.settings as cfg
    from limen.cli import lab_plan

    for permesso in (True, False):
        impostazioni = Settings.model_validate({"lab": {"planner_allowed": permesso}})
        monkeypatch.setattr(cfg, "get_settings", lambda s=impostazioni: s)
        assert (await lab_plan.refusal() is None) is permesso


def test_the_planner_rotates_over_the_three_hazards() -> None:
    giorni = [datetime(2026, 12, d, tzinfo=UTC) for d in (8, 9, 10)]
    assert {jobs.planner_hazard(g) for g in giorni} == {h.value for h in HazardType}


async def test_the_planner_job_skips_without_calling_the_model_at_the_daily_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.cli import lab_plan
    from limen.core import lab_broker
    from limen.data.repos import lab_proposte_repo

    async def _oggi(*, baseline: bool = False) -> tuple[int, int]:
        return lab_broker.policy().max_proposals_per_day, 0

    async def _mai(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("il modello non va chiamato a tetto pieno")

    monkeypatch.setattr(lab_proposte_repo, "oggi", _oggi)
    monkeypatch.setattr(lab_plan, "session", _mai)
    deps: Any = SimpleNamespace(
        settings=Settings.model_validate({"lab": {"planner_allowed": True}})
    )
    out = await jobs.run_lab_planner(deps)
    assert out["status"] == "skipped"


async def test_the_planner_job_runs_one_session_under_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.cli import lab_plan
    from limen.data.repos import lab_proposte_repo

    async def _oggi(*, baseline: bool = False) -> tuple[int, int]:
        return 0, 0

    chiamate: list[tuple[str, bool]] = []

    async def _session(hazard: str, *, baseline: bool, now: Any = None) -> dict[str, Any]:
        chiamate.append((hazard, baseline))
        return {"outcome": "ok"}

    monkeypatch.setattr(lab_proposte_repo, "oggi", _oggi)
    monkeypatch.setattr(lab_plan, "session", _session)
    deps: Any = SimpleNamespace(
        settings=Settings.model_validate({"lab": {"planner_allowed": True}})
    )
    assert await jobs.run_lab_planner(deps) == {"outcome": "ok"}
    assert len(chiamate) == 1
    assert chiamate[0][1] is False


# ---------------------------------------------------------------------------
# Un racconto «non fedele» si rifà una volta, poi il testo deterministico
# ---------------------------------------------------------------------------


class _Analysis:
    def model_dump(self) -> dict[str, Any]:
        return {"driver": "rain"}


class _Analyst:
    def __init__(self) -> None:
        self.calls = 0

    async def analyse(self, _a: Any) -> _Analysis:
        self.calls += 1
        return _Analysis()


class _Briefer:
    async def brief(self, _a: Any, *, analysis: Any) -> str:
        return "Racconto nuovo."

    def user_message(self, _a: Any, _an: Any) -> str:
        return "ingresso"


def _esistente(
    *, fedelta: dict[str, Any] | None, analisi: dict[str, Any] | None = None, run_id: int = 7
) -> spiegazioni_repo.Spiegazione:
    return spiegazioni_repo.Spiegazione(
        aoi_id="it-x",
        hazard=HazardType.LANDSLIDE,
        run_id=run_id,
        livello="High",
        scritta=datetime(2026, 12, 8, tzinfo=UTC),
        modello="m",
        ripiego=False,
        testo="vecchio",
        analisi=analisi,
        fedelta=fedelta,
    )


def _patch(monkeypatch: pytest.MonkeyPatch, esistente: Any) -> dict[str, Any]:
    scritto: dict[str, Any] = {}

    async def _summary(*_a: Any) -> object:
        return object()

    async def _leggi(*_a: Any) -> Any:
        return esistente

    async def _scrivi(**kw: Any) -> None:
        scritto.update(kw)

    monkeypatch.setattr(be.assessment_repo, "summary_for_region", _summary)
    monkeypatch.setattr(be.spiegazioni_repo, "leggi", _leggi)
    monkeypatch.setattr(be.spiegazioni_repo, "scrivi", _scrivi)
    monkeypatch.setattr(be, "briefing_di_ripiego", lambda _a: "Testo deterministico.")
    return scritto


async def _enrich(analyst: _Analyst) -> int:
    return await be._enrich_one(
        analyst=analyst,  # type: ignore[arg-type]
        briefer=_Briefer(),  # type: ignore[arg-type]
        aoi_id="it-x",
        hazard=HazardType.LANDSLIDE,
        run_id=7,
        livello="High",
        modello="m",
    )


async def test_unfaithful_narrative_is_redone_once_then_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Primo verdetto «non fedele» sullo stesso sweep: si rifà, e si marca.
    analyst = _Analyst()
    scritto = _patch(monkeypatch, _esistente(fedelta={"fedele": False}))
    assert await _enrich(analyst) == 1
    assert analyst.calls == 1
    assert scritto["ripiego"] is False
    assert scritto["testo"] == "Racconto nuovo."
    assert scritto["analisi"][be._RIFATTA] is True

    # Il racconto rifatto è ancora «non fedele»: il deterministico, ripiego, nessuna chiamata.
    analyst = _Analyst()
    scritto = _patch(
        monkeypatch, _esistente(fedelta={"fedele": False}, analisi={be._RIFATTA: True})
    )
    assert await _enrich(analyst) == 0
    assert analyst.calls == 0
    assert scritto["ripiego"] is True
    assert scritto["testo"] == "Testo deterministico."


async def test_a_null_verdict_blocks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nessun giudizio (`fedele: null`) o nessun verdetto: il racconto già scritto resta."""
    for fedelta in (None, {"fedele": None}, {"fedele": True}):
        analyst = _Analyst()
        scritto = _patch(monkeypatch, _esistente(fedelta=fedelta))
        assert await _enrich(analyst) == 0
        assert analyst.calls == 0
        assert scritto == {}
