from __future__ import annotations

import asyncio
import sys
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from copernicus_ems import sentinelhub
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from limen_satellite import job, model
from limen_satellite.app import Runner, create_app
from limen_satellite.contract import Result
from tests.conftest import ask

SLEEP = (sys.executable, "-c", "import time; time.sleep(30)")
CRASH = (sys.executable, "-c", "raise SystemExit(3)")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SATELLITE_WEIGHTS_DIR", str(tmp_path / "weights"))
    monkeypatch.setenv("CDSE_CLIENT_ID", "segreto-id")
    monkeypatch.setenv("CDSE_CLIENT_SECRET", "segreto-chiave")
    with TestClient(create_app(Runner(tmp_path / "runs", 1, SLEEP))) as c:
        yield c


def give_weights(tmp_path: Path) -> None:
    folder = tmp_path / "weights"
    folder.mkdir()
    for w in model.WEIGHTS.values():
        (folder / w.file).touch()
        (folder / w.config).touch()


def body(**changes: object) -> dict[str, object]:
    return ask(**changes).model_dump(mode="json")


def test_health_says_what_is_there_without_values(client: TestClient, tmp_path: Path) -> None:
    before = client.get("/health")
    assert before.json()["ready"] is False
    assert before.json()["weights"] == {"flood": False, "wildfire": False}
    give_weights(tmp_path)
    after = client.get("/health")
    assert after.json()["ready"] is True
    assert "segreto" not in after.text
    assert str(tmp_path) not in after.text


def test_without_weights_nothing_starts(client: TestClient) -> None:
    assert client.post("/analyses", json=body()).status_code == 503


def test_one_analysis_at_a_time(client: TestClient, tmp_path: Path) -> None:
    give_weights(tmp_path)
    assert client.post("/cost", json=body()).json()["units"] > 0
    assert client.post("/analyses", json=body()).status_code == 202
    second = client.post("/analyses", json=body(id="flood-040013-20260510"))
    assert second.status_code == 409
    assert "flood-040012-20260510" in second.json()["detail"]
    assert client.get("/analyses/flood-040012-20260510").json()["running"] is True


@pytest.mark.parametrize("wrong", [{"hazard": "landslide"}, {"id": "../../etc/passwd"}])
def test_bad_requests_are_refused(client: TestClient, wrong: dict[str, str]) -> None:
    assert client.post("/analyses", json=body() | wrong).status_code == 422


def test_an_unknown_analysis_is_not_found(client: TestClient) -> None:
    assert client.get("/analyses/flood-999999-20260510").status_code == 404


async def finish(runner: Runner) -> None:
    async with asyncio.timeout(10):
        while runner.current is not None:  # noqa: ASYNC110
            await asyncio.sleep(0.02)


@pytest.mark.parametrize(
    ("command", "minutes", "reason"), [(CRASH, 1, "failed"), (SLEEP, 0.003, "timeout")]
)
async def test_a_run_that_breaks_is_not_run(
    tmp_path: Path, command: tuple[str, ...], minutes: float, reason: str
) -> None:
    runner = Runner(tmp_path, minutes, command)
    runner.start(ask())
    with pytest.raises(HTTPException):
        runner.start(ask(id="flood-040013-20260510"))
    await finish(runner)
    status = runner.status(ask().id)
    assert status is not None
    assert status.result is not None
    assert (status.result.outcome, status.result.reason) == ("not_run", reason)


async def test_a_service_stopped_halfway_says_so_and_starts_again(tmp_path: Path) -> None:
    folder = tmp_path / ask().id
    folder.mkdir()
    (folder / "ask.json").write_text(ask().model_dump_json())
    runner = Runner(tmp_path, 1, CRASH)
    status = runner.status(ask().id)
    assert status is not None
    assert status.result is not None
    assert (status.result.outcome, status.result.reason) == ("not_run", "interrupted")
    assert status.result.units is None
    runner.start(ask())
    await finish(runner)


async def test_stopping_the_service_ends_the_run(tmp_path: Path) -> None:
    runner = Runner(tmp_path, 1, SLEEP)
    runner.start(ask())
    await asyncio.sleep(0.3)
    await runner.stop()
    status = runner.status(ask().id)
    assert status is not None
    assert status.result is not None
    assert status.result.reason == "interrupted"


async def test_the_job_checks_the_weights_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SATELLITE_WEIGHTS_DIR", str(tmp_path))
    result = await job.execute(ask())
    assert (result.outcome, result.reason, result.units) == ("not_run", "weights", 0)


async def test_a_paid_request_is_sent_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """La libreria ritenta da sola se apre lei il client: spenderebbe unità non contate."""
    clients: list[object] = []

    class Hub(sentinelhub.SentinelHub):
        def __init__(self, credentials: sentinelhub.Credentials, client: httpx.AsyncClient) -> None:
            clients.append(client._transport)
            super().__init__(credentials, client)

    async def nothing(*_: object, **__: object) -> list[object]:
        return []

    monkeypatch.setenv("CDSE_CLIENT_ID", "id")
    monkeypatch.setenv("CDSE_CLIENT_SECRET", "chiave")
    monkeypatch.setattr(model, "check_weights", lambda *_: None)
    monkeypatch.setattr(job, "SentinelHub", Hub)
    monkeypatch.setattr(job, "fetch_scenes", nothing)
    result = await job.execute(ask())
    assert result.outcome == "not_observed"
    assert [type(c) for c in clients] == [httpx.AsyncHTTPTransport]


def test_a_result_cannot_hide_a_missing_measure() -> None:
    good = job.not_run(ask(), "timeout").model_dump()
    for wrong in ({"event_km2": 0.0}, {"reason": None}, {"outcome": "observed", "reason": None}):
        with pytest.raises(ValidationError):
            Result.model_validate(good | wrong)
