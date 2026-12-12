"""Una volta a settimana, le serie temporali EGMS che mancano sul disco.

Il sync per cella (`limen sync-egms`) tiene solo il GeoTIFF della velocità e
gli attributi della componente verticale: la serie completa (il CSV da ~250 MB
a tile, una colonna per acquisizione) non la scarica. Le misure as-of
(limen-core#42, limen#1036) ne hanno bisogno, e il 12/12/2026, con l'API CLMS
guasta, sono servite tile scaricate a mano dall'Explorer.

Questo job completa l'archivio da solo: per ogni tile verticale della release
configurata già presente in ``EGMS__CARTELLA`` (il GeoTIFF c'è) ma senza il
CSV, chiede lo ZIP e tiene GeoTIFF, attributi e serie. Una tile completa non
chiede niente all'archivio, quindi a regime il job non scarica byte. La release
nuova non si scarica qui: la segnala il passo notturno (`controlla_release`).

Senza chiave, o con l'API che rifiuta il token, il job non fallisce: scrive
quante tile mancano e perché (`integration.degraded`), e la settimana dopo
riprova. La copia sul disco esterno la fa lo script dell'host
(``ARCHIVE_COPY_DIR``), che copia anche ``$DATA_ROOT/egms-client``.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from egms_client import Component, EgmsError, Tile, file_release, parse_tile_id

from limen.api.dependencies import AppDependencies
from limen.api.jobs._tracking import tracked
from limen.api.jobs.ids import JOB_EGMS_SERIES
from limen.config.settings import EgmsSettings, get_settings
from limen.core.logging import get_logger
from limen.integrations._http import call_with_retry
from limen.integrations.egms import clms

log = get_logger(__name__)

#: Solo la componente verticale: le misure as-of leggono quella (#700, #42).
COMPONENT: Component = "U"


def missing_series(folder: Path, release: str) -> list[Tile]:
    """Pure sul disco: le tile verticali della release con il GeoTIFF e senza il CSV."""
    pattern = re.compile(
        rf"^EGMS_L3_(E\d+N\d+)_100km_{COMPONENT}_{re.escape(file_release(release))}_\d+\.tiff$"
    )
    out: list[Tile] = []
    for tiff in sorted(folder.glob("*.tiff")):
        m = pattern.match(tiff.name)
        if m and not tiff.with_suffix(".csv").exists():
            out.append(parse_tile_id(m.group(1)))
    return out


async def sync_series(s: EgmsSettings | None = None) -> dict[str, Any]:
    """Scarica le serie che mancano; le metriche dicono quante e quali sono rimaste fuori."""
    s = s or get_settings().egms
    folder = Path(s.cartella)
    todo = await asyncio.to_thread(missing_series, folder, s.release) if folder.is_dir() else []
    metrics: dict[str, Any] = {"release": s.release, "missing": len(todo)}
    if not todo:
        return metrics | {"downloaded": 0}
    archive = await clms.archivio(s)
    if archive is None:
        reason = clms.perche_no(s)
        log.info("egms_series.skip", reason=reason, missing=len(todo))
        return metrics | {"downloaded": 0, "status": "warn", "avvisi": [reason]}

    gate = asyncio.Semaphore(s.concorrenza)
    failed: list[str] = []

    async def one(tile: Tile) -> bool:
        async with gate:
            try:
                path = await call_with_retry(
                    lambda: archive.fetch_tile(
                        tile, COMPONENT, s.release, folder, keep=("tiff", "attributes", "csv")
                    ),
                    anche=clms._occupato,
                )
            except EgmsError as exc:
                failed.append(f"{tile[0]}/{tile[1]}")
                log.warning("egms_series.tile_rifiutata", tile=tile, error=str(exc)[:200])
                return False
            return path is not None and path.with_suffix(".csv").exists()

    done = sum(await asyncio.gather(*(one(t) for t in todo)))
    metrics |= {"downloaded": done, "failed": len(failed)}
    if failed:
        # Un avviso e non un errore: il job ha fatto il suo lavoro, è l'archivio a mancare.
        log.warning("integration.degraded", source="egms", tile_rifiutate=len(failed))
        metrics |= {
            "status": "warn",
            "avvisi": [f"{len(failed)} tile su {len(todo)} rifiutate dall'archivio EGMS"],
        }
    return metrics


async def run_egms_series(deps: AppDependencies) -> dict[str, Any]:  # noqa: ARG001
    async with tracked(JOB_EGMS_SERIES, scope="egms") as metrics:
        metrics.update(await sync_series())
        return dict(metrics)
