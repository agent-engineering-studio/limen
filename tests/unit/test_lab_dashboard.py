"""La dashboard ``#/lab``: orari dei job AI, consumi senza dollari, territori, sfidante."""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api.jobs.ids import (
    JOB_BRIEFING_ENRICHMENT,
    JOB_LAB_PLANNER,
    JOB_LIVE_EVAL,
    JOB_QUALITA_DATI,
)
from limen.config.settings import Settings
from limen.core import lab_maturity
from limen.core.models.hazard import HazardType
from limen.data.repos import (
    esperimenti_repo,
    job_runs_repo,
    lab_parameters_repo,
    lab_proposte_repo,
    model_runs_repo,
    spesa_llm_repo,
    verifiche_eventi_repo,
)
from limen.lab_agents import schedule
from limen.lab_api import dashboard
from limen.lab_api.rest import router

_ORA = datetime(2026, 12, 8, 12, 30, tzinfo=UTC)


async def _nessuna_spesa_openai(_modelli: object) -> Decimal:
    return Decimal(0)


def _impostazioni(monkeypatch: pytest.MonkeyPatch, **valori: Any) -> Settings:
    s = Settings.model_validate(valori)
    monkeypatch.setattr(dashboard, "get_settings", lambda: s)
    return s


# --- orari ------------------------------------------------------------------


def test_next_run_daily_is_the_next_hour_utc() -> None:
    planner = next(j for j in schedule.ai_jobs(Settings()) if j.job_id == JOB_LAB_PLANNER)
    assert planner.kind == "daily"
    prossima = planner.next_run(_ORA, None)
    assert prossima == datetime(2026, 12, 9, Settings().lab.planner_hour_utc, tzinfo=UTC)
    prima = _ORA.replace(hour=0, minute=0)
    assert planner.next_run(prima, None) == prima.replace(hour=Settings().lab.planner_hour_utc)


def test_next_run_interval_follows_the_last_start() -> None:
    briefing = next(j for j in schedule.ai_jobs(Settings()) if j.job_id == JOB_BRIEFING_ENRICHMENT)
    assert briefing.next_run(_ORA, None) is None
    minuti = Settings().llm.briefing_interval_minutes
    assert briefing.next_run(_ORA, _ORA) == _ORA + timedelta(minutes=minuti)


def test_weekly_live_eval_next_and_last_run() -> None:
    s = Settings.model_validate({"lab": {"live_eval_weekday": 6, "live_eval_hour_utc": 5}})
    verifica = next(j for j in schedule.ai_jobs(s) if j.job_id == JOB_LIVE_EVAL)
    assert verifica.kind == "weekly"
    # _ORA è martedì 8 dicembre 2026: la prossima è domenica 13 alle 05:30.
    assert verifica.next_run(_ORA, None) == datetime(2026, 12, 13, 5, 30, tzinfo=UTC)
    assert verifica.last_due(_ORA) == datetime(2026, 12, 6, 5, 30, tzinfo=UTC)
    domenica = datetime(2026, 12, 13, 5, 30, tzinfo=UTC)
    assert verifica.last_due(domenica) == domenica
    assert verifica.next_run(domenica, None) == datetime(2026, 12, 20, 5, 30, tzinfo=UTC)
    assert verifica.last_due(domenica - timedelta(minutes=1)) == datetime(
        2026, 12, 6, 5, 30, tzinfo=UTC
    )


def test_quality_runs_three_hours_after_the_night() -> None:
    s = Settings.model_validate({"scheduler": {"nightly_hour_utc": 23}})
    qualita = next(j for j in schedule.ai_jobs(s) if j.job_id == JOB_QUALITA_DATI)
    assert qualita.hour_utc == 2


async def test_scheduler_and_page_read_the_same_hours() -> None:
    from types import SimpleNamespace

    from limen.lab_agents import jobs

    class _Sched:
        def __init__(self) -> None:
            self.triggers: dict[str, Any] = {}

        async def add_schedule(self, _fn: Any, **kw: Any) -> None:
            self.triggers[kw["id"]] = kw["trigger"]

    s = Settings.model_validate({"lab": {"planner_hour_utc": 5}, "llm": {"eventi_ora_utc": 4}})
    sched = _Sched()
    deps: Any = SimpleNamespace(settings=s)
    await jobs.register_ai_jobs(sched, deps)  # type: ignore[arg-type]
    for job in schedule.ai_jobs(s):
        trigger = sched.triggers[job.job_id]
        if job.hour_utc is None:
            continue
        campi = {f.name: str(f) for f in trigger._fields}
        assert campi["hour"] == str(job.hour_utc)
        assert campi["minute"] == str(job.minute)
        if job.weekday is not None:
            assert (
                campi["day_of_week"]
                == ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[job.weekday]
            )
        assert str(trigger.timezone) == "UTC"


# --- dollari ----------------------------------------------------------------


def test_public_text_drops_the_cap() -> None:
    errore = "BudgetSuperatoError: tetto mensile di 10 $ raggiunto, fino al 2027-01-01"
    out = dashboard.public_text(errore)
    assert out is not None and "10" not in out and "$" not in out
    assert dashboard.public_text("RuntimeError: costo 3.5 USD oltre") == (
        "RuntimeError: costo [importo] oltre"
    )
    assert dashboard.public_text(None) is None


def test_cap_share_is_an_integer_percent() -> None:
    assert dashboard.cap_share_percent(Decimal("2.5"), Decimal("10")) == 25
    assert dashboard.cap_share_percent(Decimal("1"), Decimal("0")) is None


def _consumi(monkeypatch: pytest.MonkeyPatch, spesa: str) -> None:
    async def _spesa() -> Decimal:
        return Decimal(spesa)

    async def _per(per: str) -> list[spesa_llm_repo.Consumo]:
        return [spesa_llm_repo.Consumo(f"{per}-x", 3, 100, 50, Decimal("7.77"))]

    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese", _spesa)
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese_dei_modelli", _nessuna_spesa_openai)
    monkeypatch.setattr(spesa_llm_repo, "consumi_del_mese", _per)


def test_ai_usage_endpoint_sends_no_dollar_figure(monkeypatch: pytest.MonkeyPatch) -> None:
    _impostazioni(monkeypatch, llm={"anthropic_budget_mensile_usd": "13"})
    _consumi(monkeypatch, "3.9")
    app = FastAPI()
    app.include_router(router)
    r = TestClient(app).get("/api/lab/ai-usage")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["cap_used_percent"] == 30
    assert corpo["paused"] is False
    assert corpo["by_role"][0] == {
        "key": "origine-x",
        "calls": 3,
        "input_tokens": 100,
        "output_tokens": 50,
    }
    testo = json.dumps(corpo)
    for vietato in ("usd", "cost", "costo", "spesa", "budget", "7.77", "3.9", '"13"', ": 13"):
        assert vietato not in testo.lower(), vietato


async def test_ai_usage_at_the_cap_says_paused(monkeypatch: pytest.MonkeyPatch) -> None:
    _impostazioni(monkeypatch, llm={"anthropic_budget_mensile_usd": "10"})
    _consumi(monkeypatch, "10")
    out = await dashboard.ai_usage(_ORA)
    assert out["paused"] is True and out["resumes_on"] == "2027-01-01"
    assert out["cap_used_percent"] == 100


async def test_ai_activity_is_tokens_only(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _giorni(giorni: int) -> list[tuple[date, str, int]]:
        return [(date(2026, 12, 7), "Planner", 1200)]

    monkeypatch.setattr(spesa_llm_repo, "token_giornalieri", _giorni)
    out = await dashboard.ai_activity(30)
    assert out["rows"] == [{"day": "2026-12-07", "role": "Planner", "tokens": 1200}]


# --- job AI -----------------------------------------------------------------


def _run(job_id: str, **kw: Any) -> job_runs_repo.JobRun:
    base: dict[str, Any] = {
        "id": 1,
        "job_id": job_id,
        "scope": None,
        "started_at": _ORA - timedelta(hours=1),
        "finished_at": _ORA - timedelta(minutes=50),
        "status": "ok",
        "metrics": {"spesa_mese_usd": 4.2},
        "error": None,
        "host": "lab-agents",
    }
    return job_runs_repo.JobRun(**{**base, **kw})


async def test_ai_jobs_report_last_run_model_and_no_dollars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _impostazioni(monkeypatch)
    finestre: list[tuple[tuple[str, ...], datetime, datetime]] = []

    async def _recent(job_id: str | None = None, *, limit: int = 20) -> list[job_runs_repo.JobRun]:
        if job_id == JOB_LAB_PLANNER:
            return [_run(job_id, status="error", error="BudgetSuperatoError: tetto di 10 $")]
        if job_id == JOB_BRIEFING_ENRICHMENT:
            return [_run(job_id)]
        if job_id == JOB_LIVE_EVAL:
            gates = [{"gate": "G4", "verdict": "NO-GO", "reasons": ["costa 3 $ al mese"]}]
            return [_run(job_id, metrics={"verdict": "NO-GO", "gates": gates})]
        return []

    async def _modello(origini: Any, da: datetime, a: datetime) -> str | None:
        finestre.append((tuple(origini), da, a))
        return "claude-haiku-5-5" if "Planner" in origini else None

    async def _battito(_j: str) -> job_runs_repo.JobRun | None:
        return _run("heartbeat")

    monkeypatch.setattr(job_runs_repo, "recent", _recent)
    monkeypatch.setattr(job_runs_repo, "latest_global", _battito)
    monkeypatch.setattr(spesa_llm_repo, "ultimo_modello", _modello)
    out = await dashboard.ai_jobs(_ORA)
    per_id = {j["job_id"]: j for j in out["jobs"]}
    planner = per_id[JOB_LAB_PLANNER]
    assert planner["last_run"]["status"] == "error"
    assert planner["last_run"]["model"] == "claude-haiku-5-5"
    assert "$" not in planner["last_run"]["error"] and "10" not in planner["last_run"]["error"]
    assert planner["kind"] == "daily" and planner["overdue"] is False
    briefing = per_id[JOB_BRIEFING_ENRICHMENT]
    # Partito un'ora fa con un intervallo di dieci minuti: in ritardo.
    assert briefing["overdue"] is True
    assert per_id[JOB_QUALITA_DATI]["last_run"] is None
    # Un job che non misura non ha verdetto: None, mai un GO sottinteso.
    assert briefing["last_run"]["verdict"] is None and briefing["last_run"]["gates"] == []
    verifica = per_id[JOB_LIVE_EVAL]
    assert verifica["kind"] == "weekly" and verifica["weekday"] == 6
    assert verifica["last_run"]["verdict"] == "NO-GO"
    assert verifica["last_run"]["gates"][0]["gate"] == "G4"
    assert "$" not in verifica["last_run"]["gates"][0]["reasons"][0]
    assert "spesa" not in json.dumps(out)
    assert out["service_heartbeat_at"] is not None


# --- maturità e territori ---------------------------------------------------


def _esiti(n: int, presi: int, fondo: int) -> list[lab_maturity.Outcome]:
    return [
        lab_maturity.Outcome(
            "anticipata" if i < presi else "mancata",
            24.0 if i < presi else None,
            "Moderate" if i < fondo else "Low",
        )
        for i in range(n)
    ]


def test_maturity_levels_from_the_yaml() -> None:
    cfg = lab_maturity.config()
    assert lab_maturity.level(lab_maturity.score([], cfg), cfg) is None
    assert lab_maturity.level(lab_maturity.score(_esiti(1, 1, 0), cfg), cfg) == 0
    assert lab_maturity.level(lab_maturity.score(_esiti(60, 40, 10), cfg), cfg) == 4
    # Tanti eventi ma nessun vantaggio sul caso: non oltre il primo livello.
    assert lab_maturity.level(lab_maturity.score(_esiti(60, 10, 30), cfg), cfg) == 1


def test_maturity_thresholds_come_from_config() -> None:
    cfg = lab_maturity.MaturityConfig.model_validate(
        {
            "hit_window_hours": 12,
            "verification_lag_hours": 0,
            "levels": [{"level": 1, "min_events": 1, "min_lift": 0}],
        }
    )
    lontano = [lab_maturity.Outcome("anticipata", 48.0, None)]
    s = lab_maturity.score(lontano, cfg)
    assert s.hits == 0 and lab_maturity.level(s, cfg) == 1


def test_unverifiable_stays_out_and_zero_background_is_infinite_lift() -> None:
    s = lab_maturity.score([*_esiti(2, 1, 0), lab_maturity.Outcome("non_verificabile", None, None)])
    assert s.events == 2 and s.lift == math.inf


async def test_territory_unmeasured_region_is_none_not_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    righe = [
        verifiche_eventi_repo.RigaTerritorio("it-liguria", _ORA - timedelta(days=40), e, f, a)
        for e, f, a in (("anticipata", "Low", 20), ("mancata", "Moderate", None))
    ] + [verifiche_eventi_repo.RigaTerritorio("it-liguria", _ORA, "anticipata", "Low", 10)]

    async def _per(_h: HazardType) -> list[verifiche_eventi_repo.RigaTerritorio]:
        return righe

    async def _regioni() -> list[tuple[str, str]]:
        return [("it-liguria", "Liguria"), ("it-molise", "Molise")]

    monkeypatch.setattr(verifiche_eventi_repo, "per_territorio_corrette", _per)
    monkeypatch.setattr(verifiche_eventi_repo, "regioni", _regioni)
    out = await dashboard.territory(HazardType.LANDSLIDE)
    liguria, molise = out["regions"]
    assert liguria["events"] == 3 and liguria["hit_rate"] == pytest.approx(2 / 3)
    assert liguria["base_rate"] == pytest.approx(1 / 3)
    assert liguria["maturity"] == 1
    assert molise == {
        "aoi_id": "it-molise",
        "name": "Molise",
        "events": 0,
        "hit_rate": None,
        "base_rate": None,
        "maturity": None,
    }
    assert [p["month"] for p in out["curve"]] == ["2026-10", "2026-12"]
    assert out["curve"][-1]["events"] == 3
    assert out["hit_window_hours"] == 72


async def test_overview_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _esiti_db() -> dict[str, int]:
        return {"anticipata": 4, "non_verificabile": 2, "mancata": 3}

    async def _conti() -> dict[str, int]:
        return {"total": 40, "month": 7}

    async def _versioni(limit: int = 100) -> list[Any]:
        from types import SimpleNamespace

        return [SimpleNamespace(status="active"), SimpleNamespace(status="proposed")]

    async def _conta() -> int:
        return 11

    monkeypatch.setattr(verifiche_eventi_repo, "count_by_esito", _esiti_db)
    monkeypatch.setattr(esperimenti_repo, "conti", _conti)
    monkeypatch.setattr(lab_parameters_repo, "versions", _versioni)
    monkeypatch.setattr(lab_proposte_repo, "conta", _conta)
    assert await dashboard.overview() == {
        "verified_events": 9,
        "compared_events": 7,
        "proposals": 11,
        "experiments_total": 40,
        "experiments_month": 7,
        "active_parameters": 1,
    }


# --- campione e sfidante ----------------------------------------------------


async def test_champion_reads_the_gate_and_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    _impostazioni(monkeypatch)

    async def _ultimo(h: HazardType, *, since: datetime) -> tuple[str, datetime] | None:
        return ("7", _ORA) if h is HazardType.LANDSLIDE else None

    monkeypatch.setattr(model_runs_repo, "latest_challenger", _ultimo)
    monkeypatch.setattr(
        dashboard,
        "_mlflow_run",
        lambda _v: {
            "tags": {"gate_validazione": "True", "promoted": "False"},
            "metrics": {"backtest_hit_rate": 0.5, "backtest_far": 0.1},
        },
    )
    out = {h["hazard"]: h for h in (await dashboard.champion(_ORA))["hazards"]}
    frana = out["landslide"]
    assert frana["challenger_version"] == "7" and frana["promoted"] is False
    gate = {g["id"]: g["passed"] for g in frana["gate"]}
    assert gate == {
        "spatial_cv": True,
        "backtest_hit_rate": False,
        "backtest_far": True,
        "backtest_lead_hours": None,
    }
    assert out["flood"]["challenger_version"] is None
    assert {g["passed"] for g in out["flood"]["gate"]} == {None}

    def _giu(_v: str) -> dict[str, Any]:
        raise ConnectionError("mlflow giù")

    monkeypatch.setattr(dashboard, "_mlflow_run", _giu)
    frana = (await dashboard.champion(_ORA))["hazards"][0]
    assert {g["passed"] for g in frana["gate"]} == {None}


def test_the_public_api_mounts_no_lab_write_route() -> None:
    app = FastAPI()
    app.include_router(router)
    metodi = {m for r in app.routes for m in getattr(r, "methods", set())}
    assert metodi <= {"GET", "HEAD"}
