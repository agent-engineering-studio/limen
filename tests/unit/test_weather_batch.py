"""Il lotto meteo del notturno (#854): ordine, tetti, budget, isolamento, `job_runs`."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any

import pytest

from limen.api.jobs import weather_batch
from limen.api.jobs.weather_batch import (
    TASKS,
    WeatherTask,
    build_tasks,
    run_batch,
    run_weather_batch,
    summarize,
)
from limen.config.settings import Settings, get_settings


class _Recorder:
    """`job_runs_repo` sostituito: tiene scope, esito e metriche di ogni riga."""

    def __init__(self) -> None:
        self.rows: dict[int, dict[str, Any]] = {}

    async def start(self, job_id: str, *, scope: str | None = None) -> int | None:
        run_id = len(self.rows) + 1
        self.rows[run_id] = {"job": job_id, "scope": scope}
        return run_id

    async def finish(
        self,
        run_id: int | None,
        *,
        status: str,
        metrics: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        assert run_id is not None
        self.rows[run_id].update(status=status, metrics=dict(metrics or {}))

    @property
    def finished(self) -> list[tuple[str | None, str]]:
        return [(r["scope"], r["status"]) for r in self.rows.values()]


@pytest.fixture()
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    import limen.api.jobs._tracking as tracking

    rec = _Recorder()
    monkeypatch.setattr(tracking, "job_runs_repo", rec)
    return rec


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key in ("OPENMETEO__PROFILE", "OPENMETEO__FORECAST_URL"):
        monkeypatch.setenv(key, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _task(name: str, calls: list[str], out: dict[str, Any] | None = None, *, t: float = 5.0):
    async def run() -> dict[str, Any]:
        calls.append(name)
        return dict(out or {})

    return WeatherTask(name, run, t)


@pytest.mark.asyncio
async def test_tasks_run_in_order_each_with_its_row(recorder: _Recorder) -> None:
    calls: list[str] = []
    tasks = [_task(n, calls, {"n": i}) for i, n in enumerate(TASKS)]
    out = await run_batch(tasks, budget_s=60)
    assert calls == list(TASKS) == ["archive", "canary", "prune"]
    assert list(out) == list(TASKS)
    assert recorder.finished == [(f"weather.{n}", "ok") for n in TASKS]
    assert {r["job"] for r in recorder.rows.values()} == {"limen-nightly"}


def test_build_tasks_follows_the_declared_order() -> None:
    settings = Settings.model_validate({"weather_batch": {"canary_timeout_seconds": 42}})
    tasks = build_tasks(settings)
    assert [t.name for t in tasks] == list(TASKS)
    assert tasks[1].timeout_s == 42


@pytest.mark.asyncio
async def test_a_failing_task_does_not_stop_the_others(recorder: _Recorder) -> None:
    calls: list[str] = []

    async def boom() -> dict[str, Any]:
        raise RuntimeError("istanza vuota")

    tasks = [_task("archive", calls), WeatherTask("canary", boom, 5), _task("prune", calls)]
    out = await run_batch(tasks, budget_s=60)
    assert calls == ["archive", "prune"]
    assert recorder.finished == [
        ("weather.archive", "ok"),
        ("weather.canary", "error"),
        ("weather.prune", "ok"),
    ]
    assert out["canary"]["error_type"] == "RuntimeError"
    summary = summarize(out)
    assert summary["tasks"] == {"archive": "ok", "canary": "error", "prune": "ok"}
    assert summary["failed"] == ["canary"]
    assert summary["status"] == "error"


@pytest.mark.asyncio
async def test_a_task_over_its_timeout_is_an_error_and_the_next_runs(
    recorder: _Recorder,
) -> None:
    calls: list[str] = []

    async def slow() -> dict[str, Any]:
        await asyncio.sleep(5)
        return {}

    tasks = [WeatherTask("archive", slow, 0.01), _task("canary", calls)]
    out = await run_batch(tasks, budget_s=60)
    assert calls == ["canary"]
    assert out["archive"]["status"] == "error"
    assert out["archive"]["reason"] == "timed out after 0.01s"
    # La durata sta accanto al tetto anche quando il compito scade.
    assert summarize(out)["durations_s"]["archive"]["timeout_s"] == 0.01
    assert summarize(out)["durations_s"]["archive"]["duration_s"] >= 0.01
    assert recorder.finished == [("weather.archive", "error"), ("weather.canary", "ok")]


@pytest.mark.asyncio
async def test_the_budget_caps_the_timeout_and_skips_what_is_left(recorder: _Recorder) -> None:
    # Un orologio finto: ogni lettura avanza di 40 s.
    ticks = iter(range(0, 1000, 40))
    calls: list[str] = []
    tasks = [_task(n, calls, t=3600) for n in TASKS]
    out = await run_batch(tasks, budget_s=100, clock=lambda: float(next(ticks)))
    # inizio 0; archive legge 40 (restano 60), canary 80 (restano 20), prune 120 (finito).
    assert calls == ["archive", "canary"]
    assert out["archive"]["budget_remaining_s"] == 60
    assert out["canary"]["budget_remaining_s"] == 20
    assert out["prune"]["status"] == "skipped"
    assert out["prune"]["reason"] == "budget esaurito"
    assert recorder.finished[-1] == ("weather.prune", "skipped")


@pytest.mark.asyncio
async def test_job_runs_metrics(recorder: _Recorder) -> None:
    calls: list[str] = []
    await run_batch([_task("canary", calls, {"probes": 7, "failing": []}, t=300)], budget_s=900)
    (row,) = recorder.rows.values()
    metrics = row["metrics"]
    assert row["scope"] == "weather.canary"
    assert metrics["timeout_s"] == 300
    assert metrics["budget_remaining_s"] == pytest.approx(900, abs=1)
    assert metrics["probes"] == 7
    assert "duration_s" in metrics
    assert "status" not in metrics


@pytest.mark.asyncio
async def test_a_warning_is_an_ok_row_with_the_flag(recorder: _Recorder) -> None:
    calls: list[str] = []
    out = await run_batch([_task("canary", calls, {"status": "warn"})], budget_s=60)
    assert recorder.finished == [("weather.canary", "ok")]
    assert recorder.rows[1]["metrics"]["avviso"] is True
    summary = summarize(out)
    assert summary["tasks"] == {"canary": "warn"}
    assert "status" not in summary


@pytest.mark.asyncio
@pytest.mark.usefixtures("clean_env")
async def test_archive_skips_without_own_instance() -> None:
    settings = Settings.model_validate({"openmeteo": {"forecast_url": ""}})
    out = await weather_batch._archive(settings)
    assert out["status"] == "skipped"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failing", "status"),
    [((), None), (("rain-models",), "warn"), (("sweep", "rain-models"), "error")],
)
async def test_canary_status(
    monkeypatch: pytest.MonkeyPatch, failing: tuple[str, ...], status: str | None
) -> None:
    from datetime import UTC, datetime

    from limen.cli import weather_check
    from limen.core.weather_canary import ProbeResult

    probes = weather_check.build_probes(datetime(2026, 12, 8, tzinfo=UTC))

    async def probe(p: Any, url: str, client: Any) -> ProbeResult:
        return ProbeResult(probe=p, url=url, error="vuota" if p.name in failing else None)

    monkeypatch.setattr(weather_check, "run_probe", probe)
    out = await weather_batch._canary()
    assert out["probes"] == len(probes)
    assert out["failing"] == list(failing)
    assert out.get("status") == status
    by_name = {p.name: p for p in probes}
    assert sum(out["failures_by_endpoint"].values()) == len(failing)
    assert set(out["failures_by_endpoint"]) == {by_name[n].endpoint for n in failing}


@pytest.mark.asyncio
@pytest.mark.usefixtures("clean_env")
async def test_run_weather_batch_never_raises(
    recorder: _Recorder, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_a: Any) -> dict[str, Any]:
        raise OSError("disco pieno")

    async def ok() -> dict[str, Any]:
        return {"exit_code": 0}

    monkeypatch.setattr(weather_batch, "_archive", boom)
    monkeypatch.setattr(weather_batch, "_canary", ok)
    monkeypatch.setattr(weather_batch, "_prune", ok)
    out = await run_weather_batch(Settings())
    assert out["failed"] == ["archive"]
    assert [scope for scope, _ in recorder.finished] == [f"weather.{n}" for n in TASKS]


@pytest.mark.asyncio
async def test_the_step_row_carries_counts_durations_and_failures(recorder: _Recorder) -> None:
    calls: list[str] = []
    archive = {
        "runs_archived": 3,
        "runs_skipped": 9,
        "runs_failed": 1,
        "bytes_written": 4096,
        "failures_by_model": {"icon_d2": 1},
        "status": "error",
    }
    canary = {"probes": 7, "failing": ["x"], "failures_by_endpoint": {"flood": 1}}
    tasks = [
        _task("archive", calls, archive, t=3600),
        _task("canary", calls, canary, t=300),
        _task("prune", calls, {"runs_pruned": 2, "pruned_by_model": {"icon_d2": 2}}, t=600),
    ]
    summary = summarize(await run_batch(tasks, budget_s=5400))
    assert {k: summary[k] for k in weather_batch.SUMMARY_COUNTS} == {
        "runs_archived": 3,
        "runs_skipped": 9,
        "runs_failed": 1,
        "runs_pruned": 2,
        "bytes_written": 4096,
    }
    assert summary["failures"] == {
        "archive.failures_by_model": {"icon_d2": 1},
        "canary.failures_by_endpoint": {"flood": 1},
    }
    assert {n: d["timeout_s"] for n, d in summary["durations_s"].items()} == {
        "archive": 3600,
        "canary": 300,
        "prune": 600,
    }
    assert all(isinstance(d["duration_s"], float) for d in summary["durations_s"].values())
    # Le righe dei compiti portano i loro conteggi.
    archive_row = recorder.rows[1]["metrics"]
    assert archive_row["runs_archived"] == 3
    assert archive_row["bytes_written"] == 4096
    assert recorder.rows[3]["metrics"]["runs_pruned"] == 2


def test_timeouts_come_from_settings() -> None:
    settings = Settings()
    assert [t.timeout_s for t in build_tasks(settings)] == [3600, 300, 600]
    assert settings.weather_batch.budget_seconds == 5400


@pytest.mark.asyncio
@pytest.mark.usefixtures("clean_env")
async def test_archive_reports_the_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.cli import weather_archive

    async def archive() -> dict[str, Any]:
        return {"runs_archived": 2, "runs_failed": 1, "failures_by_model": {"m": 1}}

    monkeypatch.setattr(weather_archive, "archive", archive)
    settings = Settings.model_validate(
        {"openmeteo": {"forecast_url": "http://om:8080/v1/forecast"}}
    )
    monkeypatch.setattr("limen.integrations.openmeteo.profile.on_instance", lambda *_a: True)
    out = await weather_batch._archive(settings)
    assert out["runs_archived"] == 2
    assert out["status"] == "error"


@pytest.mark.asyncio
async def test_prune_reports_the_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.cli import weather_archive

    monkeypatch.setattr(weather_archive, "prune_runs", lambda: {"runs_pruned": 5})
    assert await weather_batch._prune() == {"runs_pruned": 5}
