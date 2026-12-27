"""``python -m limen_satellite.job CARTELLA``: esegue l'analisi scritta in ``ask.json``.

Scrive ``result.json`` solo quando è completo: una cartella senza quel file è un'analisi che
non è arrivata in fondo.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from copernicus_ems.client import open_client
from copernicus_ems.errors import EmsError
from copernicus_ems.scenes import Scene, fetch_scenes
from copernicus_ems.sentinelhub import Credentials, SentinelHub

from limen_satellite import config, model, water
from limen_satellite.analysis import Analysis, UnitsError
from limen_satellite.contract import Ask, Reason, Result

log = logging.getLogger(__name__)


def write(folder: Path, result: Result) -> None:
    part = folder / "result.part"
    part.write_text(result.model_dump_json(), encoding="utf-8")
    part.replace(folder / "result.json")


def not_run(ask: Ask, reason: Reason, units: float | None = None) -> Result:
    w = model.WEIGHTS[ask.hazard]
    return Result(
        id=ask.id,
        hazard=ask.hazard,
        event_at=ask.event_at,
        outcome="not_run",
        reason=reason,
        model=w.name,
        revision=w.revision,
        units=None if units is None else round(units, 1),
    )


async def execute(ask: Ask) -> Result:
    cfg = config.load()
    weights = config.weights_dir()
    try:
        model.check_weights(weights, ask.hazard)
    except model.WeightsError:
        log.exception("weights refused")
        return not_run(ask, "weights", 0)
    try:
        credentials = Credentials.from_env()
    except (EmsError, OSError, ValueError):
        return not_run(ask, "no_credentials", 0)
    west, south, east, north = ask.bounds
    ring = [[west, south], [east, south], [east, north], [west, north], [west, south]]
    # Senza un client suo SentinelHub ritenta da solo, e ogni tentativo può costare unità che
    # nessuno conta: qui li fa e li conta `Analysis`.
    async with open_client(timeout=60) as web, httpx.AsyncClient(timeout=300) as paid:
        hub = SentinelHub(credentials, paid)

        async def catalogue(collection: str, start: datetime, end: datetime) -> list[Scene]:
            area = {"type": "Polygon", "coordinates": [ring]}
            return await fetch_scenes(web, area, start, end, collections=(collection,))

        analysis = Analysis(
            ask=ask,
            cfg=cfg,
            hub=hub,
            catalogue=catalogue,
            predict=lambda: model.load(weights, ask.hazard, cfg.threads),
            water=water.permanent,
            now=datetime.now(UTC),
        )
        try:
            return await analysis.run()
        except UnitsError:
            return not_run(ask, "units", analysis.units)
        except (EmsError, httpx.HTTPError):
            log.exception("Copernicus did not answer")
            return not_run(ask, "source_unavailable", analysis.units)
        except Exception:
            log.exception("analysis failed")
            return not_run(ask, "failed", analysis.units)


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    folder = Path(sys.argv[1])
    ask = Ask.model_validate_json((folder / "ask.json").read_text(encoding="utf-8"))
    start = time.monotonic()
    result = asyncio.run(execute(ask))
    write(folder, result.model_copy(update={"seconds": round(time.monotonic() - start, 1)}))
    log.info("done: %s %s", result.outcome, result.reason or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
