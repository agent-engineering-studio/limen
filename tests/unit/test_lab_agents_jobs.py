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
    JOB_LAB_DECIDER,
    JOB_LAB_PLANNER,
    JOB_LIVE_EVAL,
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.config.settings import Settings
from limen.core.models.hazard import HazardType
from limen.data.repos import spiegazioni_repo
from limen.lab_agents import jobs


@pytest.fixture(autouse=True)
def _non_in_pausa(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.core import lab_control

    async def _no() -> bool:
        return False

    monkeypatch.setattr(lab_control, "is_paused", _no)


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
    # `deps` è un SimpleNamespace al posto di AppDependencies: il registro legge solo i settings.
    registered = await jobs.register_ai_jobs(scheduler, deps)  # type: ignore[arg-type]
    assert registered == scheduler.ids
    assert set(registered) == {
        JOB_BRIEFING_ENRICHMENT,
        JOB_FEDELTA_RACCONTI,
        JOB_RACCOLTA_EVENTI,
        JOB_QUALITA_DATI,
        JOB_LAB_PLANNER,
        JOB_LAB_DECIDER,
        JOB_LIVE_EVAL,
    }
    # Gli id di oggi non cambiano: la storia in `job_runs` continua.
    assert JOB_BRIEFING_ENRICHMENT == "limen-briefing-enrichment"
    assert JOB_FEDELTA_RACCONTI == "limen-fedelta-racconti"
    assert JOB_RACCOLTA_EVENTI == "limen-raccolta-eventi"
    assert JOB_QUALITA_DATI == "limen-qualita-dati"
    assert JOB_LAB_PLANNER == "limen-lab-planner"
    assert JOB_LAB_DECIDER == "limen-lab-decider"


async def test_planner_allowed_for_lab_role(monkeypatch: pytest.MonkeyPatch) -> None:
    """Con `limen_lab_agents` che scrive `spesa_llm` (125) il ruolo non è un motivo di rifiuto."""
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
        analyst=analyst,  # type: ignore[arg-type]  # finto: non è un RiskAnalystNode
        briefer=_Briefer(),  # type: ignore[arg-type]  # finto: non è un BriefingNode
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


# ---------------------------------------------------------------------------
# Il ripiego per infedeltà dura quanto il run e la classe; due tick da `_run`
# ---------------------------------------------------------------------------


async def test_two_ticks_through_run_fallback_is_sticky_for_same_run_and_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager

    from limen.data.repos.job_runs_repo import JobRun

    now = datetime.now(UTC)
    corse = [
        JobRun(
            id=1,
            job_id="limen-hourly-monitoring",
            scope="it-x",
            started_at=now,
            finished_at=now,
            status="ok",
            metrics={
                "llm_called": False,
                "assessment_id": 7,
                "hazard": "landslide",
                "cells_by_level": {"High": 3},
            },
            error=None,
            host="t",
        )
    ]
    # Lo stato della riga `spiegazioni_regione` della regione, in memoria.
    riga: dict[str, Any] = {
        "run_id": 7,
        "livello": "High",
        "ripiego": False,
        "analisi": {"driver": "rain"},
        "fedelta": {"fedele": False},
    }
    chiamate = {"analyst": 0}

    def _corrente() -> spiegazioni_repo.Spiegazione:
        return spiegazioni_repo.Spiegazione(
            aoi_id="it-x",
            hazard=HazardType.LANDSLIDE,
            run_id=riga["run_id"],
            livello=riga["livello"],
            scritta=now,
            modello="m",
            ripiego=riga["ripiego"],
            testo="t",
            analisi=riga["analisi"],
            fedelta=riga["fedelta"],
        )

    async def _finished(job: str, *, hours: int) -> list[Any]:
        return corse if job == "limen-hourly-monitoring" else []

    async def _summary(*_a: Any) -> object:
        return object()

    async def _leggi(*_a: Any) -> Any:
        return _corrente()

    async def _scrivi(**kw: Any) -> None:
        riga.update(
            run_id=kw["run_id"],
            livello=kw["livello"],
            ripiego=kw["ripiego"],
            analisi=kw["analisi"],
            # Una riscrittura azzera il verdetto; il test lo rimette «non fedele»
            # per i tick in cui il revisore ha giudicato il testo rifatto.
            fedelta=None,
        )

    async def _recenti(_h: int) -> dict[tuple[str, str], str]:
        return {} if riga["ripiego"] else {("it-x", "landslide"): riga["livello"]}

    async def _non_fedeli() -> dict[tuple[str, str], tuple[int, str]]:
        f = riga["fedelta"]
        if riga["ripiego"] or not f or f.get("fedele") is not False:
            return {}
        return {("it-x", "landslide"): (riga["run_id"], riga["livello"])}

    async def _fermi(marca: str) -> dict[tuple[str, str], tuple[int, str]]:
        if riga["ripiego"] and (riga["analisi"] or {}).get(marca):
            return {("it-x", "landslide"): (riga["run_id"], riga["livello"])}
        return {}

    class _A(_Analyst):
        async def analyse(self, a: Any) -> _Analysis:
            chiamate["analyst"] += 1
            return await super().analyse(a)

    @asynccontextmanager
    # Generatore asincrono finto per `tracked`: il tipo di ritorno non serve al test.
    async def _tracked(_job: str, *, scope: str | None = None):  # type: ignore[no-untyped-def]
        yield {}

    async def _nulla(*_a: Any, **_k: Any) -> Any:
        return [] if _k.get("limite") else None

    async def _quota(_h: int) -> spiegazioni_repo.QuotaRipiego:
        return spiegazioni_repo.QuotaRipiego(testi=0, ripiego=0, ultimo_dall_ai=None)

    sr = be.spiegazioni_repo
    monkeypatch.setattr(be.job_runs_repo, "finished_since", _finished)
    monkeypatch.setattr(be.assessment_repo, "summary_for_region", _summary)
    monkeypatch.setattr(sr, "leggi", _leggi)
    monkeypatch.setattr(sr, "scrivi", _scrivi)
    monkeypatch.setattr(sr, "recenti", _recenti)
    monkeypatch.setattr(sr, "non_fedeli", _non_fedeli)
    monkeypatch.setattr(sr, "ripiego_per_infedelta", _fermi)
    monkeypatch.setattr(sr, "da_tradurre", _nulla)
    monkeypatch.setattr(sr, "quota_ripiego", _quota)
    monkeypatch.setattr(be, "tracked", _tracked)
    monkeypatch.setattr(be, "briefing_di_ripiego", lambda _a: "Deterministico.")
    monkeypatch.setattr(be, "RiskAnalystAgent", lambda _c: _A())
    monkeypatch.setattr(be, "BriefingAgent", lambda _c, grounding=None: _Briefer())
    deps: Any = SimpleNamespace(
        settings=Settings(),
        llm_factory=SimpleNamespace(create=lambda _r: object()),
        grounding_service=None,
    )

    await be.run_briefing_enrichment(deps)  # tick 1: rifatto, non è ancora un ripiego
    assert chiamate["analyst"] == 1
    assert riga["ripiego"] is False
    assert riga["analisi"][be._RIFATTA] is True

    riga["fedelta"] = {"fedele": False}  # il revisore giudica ancora «non fedele»
    await be.run_briefing_enrichment(deps)  # tick 2: ripiego marcato, niente chiamata
    assert chiamate["analyst"] == 1
    assert riga["ripiego"] is True

    await be.run_briefing_enrichment(deps)  # tick 3: stesso run e classe, resta fermo
    assert chiamate["analyst"] == 1
    assert riga["ripiego"] is True

    corse[0] = JobRun(
        id=2,
        job_id="limen-hourly-monitoring",
        scope="it-x",
        started_at=now,
        finished_at=now,
        status="ok",
        metrics={
            "llm_called": False,
            "assessment_id": 8,
            "hazard": "landslide",
            "cells_by_level": {"High": 3},
        },
        error=None,
        host="t",
    )
    await be.run_briefing_enrichment(deps)  # nuovo run: racconto nuovo
    assert chiamate["analyst"] == 2
    assert riga["ripiego"] is False


# ---------------------------------------------------------------------------
# Il ruolo, il «nessun modello», la settimana prima
# ---------------------------------------------------------------------------


def test_lab_agents_fails_closed_unless_it_is_limen_lab_agents() -> None:
    from limen.cli.lab_agents import owner_refusal

    assert owner_refusal("limen_lab_agents", allow_owner=False) is None
    assert owner_refusal("limen", allow_owner=True) is None
    for ruolo in ("limen", "limen_lab"):
        motivo = owner_refusal(ruolo, allow_owner=False)
        assert motivo is not None
        assert "DB__LAB_AGENTS_PASSWORD" in motivo


async def test_the_no_model_provider_never_answers_and_agents_fall_back() -> None:
    from limen.agents.llm_factory.base import LlmFactoryError
    from limen.agents.llm_factory.resolver import resolve_llm_factory

    factory = resolve_llm_factory(Settings.model_validate({"llm": {"provider": "none"}}))
    assert factory.provider == "none"
    with pytest.raises(LlmFactoryError):
        await factory.create("Briefing").chat([])


async def test_the_weekly_comparison_finds_last_weeks_nightly_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager

    from limen.data.repos import qualita_dati_repo

    visto: dict[str, Any] = {}

    class _Conn:
        async def fetchval(self, sql: str, *args: Any) -> Any:
            visto["sql"] = sql
            visto["args"] = args
            return {"non_misurate": {"flood": 0.01}}

    @asynccontextmanager
    async def _acquire():  # type: ignore[no-untyped-def]  # finto `acquire`, come sopra
        yield _Conn()

    monkeypatch.setattr(qualita_dati_repo, "acquire", _acquire)
    out = await qualita_dati_repo.settimana_prima(datetime.now(UTC))
    assert out == {"non_misurate": {"flood": 0.01}}
    assert qualita_dati_repo.JOB == JOB_QUALITA_DATI
    # Il nuovo id, e la riga di una settimana fa scritta ancora dalla notte.
    assert visto["args"][0] == JOB_QUALITA_DATI
    assert visto["args"][3:] == ("limen-nightly", "qualita_dati")


async def test_the_planner_job_skips_while_the_lab_is_paused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.cli import lab_plan
    from limen.core import lab_control

    async def _si() -> bool:
        return True

    async def _mai(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("in pausa il planner non parte")

    monkeypatch.setattr(lab_control, "is_paused", _si)
    monkeypatch.setattr(lab_plan, "session", _mai)
    deps: Any = SimpleNamespace(
        settings=Settings.model_validate({"lab": {"planner_allowed": True}})
    )
    out = await jobs.run_lab_planner(deps)
    assert out == {"status": "skipped", "reason": "laboratorio in pausa"}


def test_lab_agents_dependencies_resolve_the_factory_and_the_kg() -> None:
    """Solo `lab-agents` costruisce una fabbrica LLM; il grounding solo con il KG acceso."""
    from limen.agents.llm_factory.stub import StubLlmClientFactory
    from limen.lab_agents.dependencies import LabAgentsDependencies

    spento = LabAgentsDependencies.build(
        settings=Settings.model_validate({"llm": {"provider": "none"}})
    )
    assert spento.llm_factory.provider == "none"
    assert spento.grounding_service is None

    stub = StubLlmClientFactory()
    acceso = LabAgentsDependencies.build(
        settings=Settings.model_validate({"kg": {"enabled": True}}), llm_factory=stub
    )
    assert acceso.llm_factory is stub
    assert acceso.grounding_service is not None


async def test_catch_up_runs_only_the_daily_jobs_missed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dopo un riavvio si recupera la corsa giornaliera persa, non quella già fatta."""
    from limen.data.repos import job_runs_repo

    settings = Settings.model_validate({"lab": {"planner_hour_utc": 7}})
    now = datetime(2026, 12, 9, 8, 45, tzinfo=UTC)
    started = {JOB_LAB_PLANNER: datetime(2026, 12, 8, 7, 0, tzinfo=UTC)}
    started |= {j.job_id: now for j in jobs.ai_jobs(settings) if j.job_id != JOB_LAB_PLANNER}

    async def _latest(job_id: str) -> Any:
        return SimpleNamespace(started_at=started[job_id])

    monkeypatch.setattr(job_runs_repo, "latest_global", _latest)
    added: list[Any] = []

    class _S:
        async def add_job(self, fn: Any, **kw: Any) -> None:
            added.append(fn)

    deps: Any = SimpleNamespace(settings=settings)
    assert await jobs.catch_up_missed(_S(), deps, now=now) == [JOB_LAB_PLANNER]  # type: ignore[arg-type]
    assert len(added) == 1

    started[JOB_LAB_PLANNER] = datetime(2026, 12, 9, 7, 0, 2, tzinfo=UTC)
    assert await jobs.catch_up_missed(_S(), deps, now=now) == []  # type: ignore[arg-type]


def test_last_due_is_today_after_the_hour_and_yesterday_before() -> None:
    settings = Settings.model_validate({"lab": {"planner_hour_utc": 7}})
    planner = next(j for j in jobs.ai_jobs(settings) if j.job_id == JOB_LAB_PLANNER)
    today = datetime(2026, 12, 9, 7, 0, tzinfo=UTC)
    assert planner.last_due(datetime(2026, 12, 9, 8, 45, tzinfo=UTC)) == today
    assert planner.last_due(today) == today
    assert planner.last_due(datetime(2026, 12, 9, 6, 59, tzinfo=UTC)) == datetime(
        2026, 12, 8, 7, 0, tzinfo=UTC
    )
    decider = next(j for j in jobs.ai_jobs(settings) if j.job_id == JOB_LAB_DECIDER)
    assert decider.last_due(today) is None
