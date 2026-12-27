"""Il servizio HTTP: una sola analisi alla volta, in un processo che si può fermare."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from copernicus_ems.errors import EmsError
from copernicus_ems.sentinelhub import Credentials
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from limen_satellite import config, job, model
from limen_satellite.analysis import check, max_cost
from limen_satellite.contract import RUN_ID, Ask, Reason, Result

log = logging.getLogger(__name__)

COMMAND = (sys.executable, "-m", "limen_satellite.job")


class Status(BaseModel):
    id: str
    running: bool
    result: Result | None = None


class Runner:
    def __init__(self, folder: Path, minutes: float, command: Sequence[str] = COMMAND) -> None:
        self._folder, self._seconds, self._command = folder, minutes * 60, command
        self._task: asyncio.Task[None] | None = None
        self.current: str | None = None

    def start(self, ask: Ask) -> None:
        """Solo se nessun'altra è in corso. Nessuna attesa fra il controllo e l'avvio."""
        if self.current is not None:
            raise HTTPException(409, f"another analysis is running: {self.current}")
        folder = self._folder / ask.id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "result.json").unlink(missing_ok=True)
        (folder / "ask.json").write_text(ask.model_dump_json(), encoding="utf-8")
        self.current = ask.id
        self._task = asyncio.create_task(self._run(ask, folder))

    async def _run(self, ask: Ask, folder: Path) -> None:
        reason: Reason = "failed"
        try:
            process = await asyncio.create_subprocess_exec(*self._command, str(folder))
            try:
                async with asyncio.timeout(self._seconds):
                    code = await process.wait()
                log.info("analysis %s ended with %s", ask.id, code)
            except TimeoutError:
                reason = "timeout"
            except asyncio.CancelledError:
                reason = "interrupted"
                raise
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
                if not (folder / "result.json").exists():
                    job.write(folder, job.not_run(ask, reason))
        except OSError:
            log.exception("analysis %s could not start", ask.id)
            job.write(folder, job.not_run(ask, "failed"))
        finally:
            self.current = None

    def status(self, run: str) -> Status | None:
        folder = self._folder / run
        if self.current == run:
            return Status(id=run, running=True)
        with contextlib.suppress(FileNotFoundError, ValueError):
            text = (folder / "result.json").read_text(encoding="utf-8")
            return Status(id=run, running=False, result=Result.model_validate_json(text))
        with contextlib.suppress(FileNotFoundError, ValueError):
            # Avviata e mai finita: il servizio si è spento a metà.
            ask = Ask.model_validate_json((folder / "ask.json").read_text(encoding="utf-8"))
            return Status(id=run, running=False, result=job.not_run(ask, "interrupted"))
        return None

    async def stop(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task


def credentials_present() -> bool:
    try:
        Credentials.from_env()
    except (EmsError, OSError, ValueError):
        return False
    return True


def weights_present() -> dict[str, bool]:
    """Se i file ci sono; l'impronta si controlla prima di ogni analisi."""
    folder = config.weights_dir()
    return {
        h: (folder / w.file).is_file() and (folder / w.config).is_file()
        for h, w in model.WEIGHTS.items()
    }


def create_app(runner: Runner | None = None) -> FastAPI:
    cfg = config.load()
    run = runner or Runner(config.runs_dir(), cfg.limits.minutes)

    @contextlib.asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        yield
        await run.stop()

    app = FastAPI(title="limen-satellite", lifespan=life)

    def cost_of(ask: Ask) -> float:
        try:
            cost = max_cost(ask.hazard, check(ask, datetime.now(UTC), cfg), cfg)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if cost > cfg.limits.units:
            raise HTTPException(422, f"{cost:.0f} units needed, {cfg.limits.units:.0f} allowed")
        return cost

    @app.get("/health")
    async def health() -> dict[str, Any]:
        weights, credentials = weights_present(), credentials_present()
        return {
            "ready": credentials and any(weights.values()),
            "weights": weights,
            "credentials": credentials,
            "running": run.current,
        }

    @app.post("/cost")
    async def cost(ask: Ask) -> dict[str, float]:
        """Quanto può costare al massimo: chi tiene il registro prenota prima di avviare."""
        return {"units": cost_of(ask)}

    @app.post("/analyses", status_code=202)
    async def start(ask: Ask) -> Status:
        cost_of(ask)
        if not credentials_present() or not weights_present()[ask.hazard]:
            raise HTTPException(503, "weights or credentials are missing")
        run.start(ask)
        return Status(id=ask.id, running=True)

    @app.get("/analyses/{run_id}")
    async def read(run_id: str) -> Status:
        found = run.status(run_id) if RUN_ID.match(run_id) else None
        if found is None:
            raise HTTPException(404, "unknown analysis")
        return found

    return app
