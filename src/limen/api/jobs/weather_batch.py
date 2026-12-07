"""Il lotto meteo del notturno (#854): i lavori meteo della notte, in ordine.

Tre compiti, in quest'ordine:

1. ``archive`` — le corse emesse dall'istanza propria, prima che il bucket le
   perda (``limen weather-archive``, #855);
2. ``canary`` — ogni consumatore riceve le sue variabili con i suoi modelli?
   (``limen weather-check``, #862): dopo l'archivio, così una notte in cui
   l'istanza è vuota lo dice anche quando l'archivio ha fallito;
3. ``prune`` — le corse più vecchie di ``OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS``.

Non è uno schedule: gira dentro ``limen-nightly`` come un suo passo
(``.claude/rules/scheduler.md``, «tre cadenze»). Ogni compito ha la sua riga in
``job_runs`` (``scope=weather.<compito>``) con tetto, budget rimasto ed esito,
e il passo del notturno ha la sua col riepilogo. Un compito che fallisce o
scade non ferma i successivi; il lotto non solleva, e il notturno prosegue.

Il budget è il tempo dell'intero lotto: il tetto effettivo di un compito è il
minore fra il suo e il budget rimasto, e un compito che non trova più budget
si registra come saltato.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_NIGHTLY
from limen.core.logging import get_logger

if TYPE_CHECKING:
    from limen.config.settings import Settings

log = get_logger(__name__)

#: L'ordine dei compiti: quello che i test e le righe di `job_runs` si aspettano.
TASKS = ("archive", "canary", "prune")

SCOPE_PREFIX = "weather."


@dataclass(frozen=True, slots=True)
class WeatherTask:
    name: str
    run: Callable[[], Awaitable[dict[str, Any]]]
    timeout_s: float


async def run_batch(
    tasks: Sequence[WeatherTask],
    *,
    budget_s: float,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, dict[str, Any]]:
    """Esegue i compiti in ordine, ognuno tracciato. Ritorna l'esito per compito."""
    started = clock()
    out: dict[str, dict[str, Any]] = {}
    for task in tasks:
        remaining = budget_s - (clock() - started)
        async with tracked(JOB_NIGHTLY, scope=f"{SCOPE_PREFIX}{task.name}") as metrics:
            metrics["timeout_s"] = task.timeout_s
            metrics["budget_remaining_s"] = round(max(remaining, 0.0), 3)
            if remaining <= 0:
                metrics["status"] = "skipped"
                metrics["reason"] = "budget esaurito"
            else:
                limit = min(task.timeout_s, remaining)
                try:
                    metrics.update(await asyncio.wait_for(task.run(), timeout=limit))
                except TimeoutError:
                    log.error("job.weather_batch.timeout", task=task.name, timeout_s=limit)
                    metrics["status"] = "error"
                    metrics["reason"] = f"timed out after {limit:g}s"
                except Exception as exc:
                    log.error(
                        "job.weather_batch.task_failed",
                        task=task.name,
                        error=str(exc),
                        error_type=type(exc).__name__,
                    )
                    metrics["status"] = "error"
                    metrics["error_type"] = type(exc).__name__
            # `tracked` toglie `status` dalle metriche all'uscita: si copia prima.
            out[task.name] = {"status": "ok", **metrics}
    return out


def summarize(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Il riepilogo per la riga del passo notturno: ``error`` se un compito è fallito."""
    failed = [name for name, r in results.items() if r["status"] == "error"]
    summary: dict[str, Any] = {"tasks": {name: r["status"] for name, r in results.items()}}
    if failed:
        summary["failed"] = failed
        summary["status"] = "error"
    return summary


async def _archive(settings: Settings) -> dict[str, Any]:
    """Senza istanza propria si salta: l'API pubblica non è un ripiego (ADR 0001)."""
    from limen.cli.weather_archive import run
    from limen.integrations.openmeteo.profile import on_instance

    if not on_instance("forecast", settings.openmeteo):
        return {"status": "skipped", "reason": "previsione sull'API pubblica (OPENMETEO__PROFILE)"}
    code = await run()
    return {"exit_code": code, **({"status": "error"} if code else {})}


async def _canary() -> dict[str, Any]:
    """Le sonde di ``limen weather-check``, senza stampa e sul client condiviso.

    ``error`` se manca il dato di una sonda indispensabile; ``warn`` (``ok``
    con l'avviso) se manca solo quello di una facoltativa, come i modelli del
    confronto che l'istanza non sincronizza.
    """
    from limen.cli.weather_check import build_probes, resolve_urls, run_probe
    from limen.integrations._http import SharedHttpClient

    urls = resolve_urls(None)
    client = await SharedHttpClient.get()
    results = [
        await run_probe(probe, urls[probe.endpoint], client)
        for probe in build_probes(datetime.now(UTC))
    ]
    failing = [r.probe.name for r in results if not r.ok]
    out: dict[str, Any] = {"probes": len(results), "failing": failing}
    if any(r.probe.required for r in results if not r.ok):
        out["status"] = "error"
    elif failing:
        out["status"] = "warn"
    return out


async def _prune() -> dict[str, Any]:
    from limen.cli.weather_archive import run

    return {"exit_code": await run(prune=True)}


def build_tasks(settings: Settings) -> list[WeatherTask]:
    cfg = settings.weather_batch
    return [
        WeatherTask("archive", lambda: _archive(settings), cfg.archive_timeout_seconds),
        WeatherTask("canary", _canary, cfg.canary_timeout_seconds),
        WeatherTask("prune", _prune, cfg.prune_timeout_seconds),
    ]


async def run_weather_batch(settings: Settings) -> dict[str, Any]:
    """Il passo ``weather_batch`` del notturno."""
    results = await run_batch(build_tasks(settings), budget_s=settings.weather_batch.budget_seconds)
    return summarize(results)


__all__ = [
    "TASKS",
    "WeatherTask",
    "build_tasks",
    "run_batch",
    "run_weather_batch",
    "summarize",
]
