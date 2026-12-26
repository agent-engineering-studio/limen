"""``limen weather-archive`` — archivia le corse emesse che mancano (#855).

Chiede all'istanza Open-Meteo propria, corsa per corsa (``run=``), la pioggia
oraria delle prime ``OPENMETEO__RUN_ARCHIVE_HOURS`` ore ai nodi del reticolo
Italia a 0,25°, e la scrive sotto ``OPENMETEO__RUN_ARCHIVE_DIR``. Rieseguibile:
una corsa già completa non si richiede. Con ``--prune`` toglie le corse più
vecchie di ``OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS`` (0 = tenerle tutte).

L'indirizzo è quello del profilo (``OPENMETEO__PROFILE``) o ``--base-url``. Non
ripiega sull'API pubblica (ADR 0001, punto 4): se è quella, esce con 2.

Esce con 1 se una corsa disponibile non si è potuta leggere: un cron se ne
accorge. Una corsa non ancora pubblicata, o già uscita dal bucket, non è un
errore.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations.openmeteo import run_archive
from limen.integrations.openmeteo.profile import endpoint_url, is_public_url

log = get_logger(__name__)


def archive_counts(outcomes: Sequence[run_archive.RunOutcome]) -> dict[str, Any]:
    """I conteggi di un giro d'archivio, per la riga di ``job_runs`` (#854).

    ``runs_skipped`` sono le corse già complete; ``runs_failed`` quelle che
    l'istanza non ha saputo dare, contate anche per modello.
    """
    counts = Counter(o.status for o in outcomes)
    failed = Counter(o.model for o in outcomes if o.status == "degraded")
    return {
        "runs_archived": counts["archived"],
        "runs_skipped": counts["complete"],
        "runs_unavailable": counts["unavailable"],
        "runs_failed": counts["degraded"],
        "nodes_added": sum(o.nodes_added for o in outcomes),
        "bytes_written": sum(o.bytes_written for o in outcomes),
        "failures_by_model": dict(sorted(failed.items())),
    }


async def archive(
    *, base_url: str | None = None, lookback_hours: int | None = None
) -> dict[str, Any] | None:
    """Archivia le corse mancanti; ``None`` senza istanza propria."""
    cfg = get_settings().openmeteo
    root = run_archive.archive_root()
    url = f"{base_url.rstrip('/')}/v1/forecast" if base_url else endpoint_url("forecast")
    if is_public_url(url):
        log.error(
            "run_archive.no_instance",
            detail="serve l'istanza propria (OPENMETEO__PROFILE) o --base-url, non l'API pubblica",
        )
        return None
    outcomes = await run_archive.archive_runs(
        url=url,
        root=root,
        models=_models(),
        nodes=run_archive.grid_nodes(),
        hours=cfg.run_archive_hours,
        lookback_hours=lookback_hours or cfg.run_archive_lookback_hours,
        now=datetime.now(UTC),
    )
    counts = archive_counts(outcomes)
    log.info("run_archive.done", root=str(root), url=url, **counts)
    return counts


def prune_runs(*, dry_run: bool = False) -> dict[str, Any]:
    """Toglie le corse oltre la ritenzione; i conteggi, per modello."""
    cfg = get_settings().openmeteo
    if cfg.run_archive_retention_days == 0:
        log.info("run_archive.prune_skipped", reason="retention_days=0, si tiene tutto")
        return {"status": "skipped", "reason": "retention_days=0", "runs_pruned": 0}
    root = run_archive.archive_root()
    older_than = datetime.now(UTC) - timedelta(days=cfg.run_archive_retention_days)
    by_model: dict[str, int] = {}
    for model in _models():
        removed = run_archive.prune(root, model, older_than=older_than, dry_run=dry_run)
        by_model[model] = len(removed)
        log.info(
            "run_archive.pruned",
            model=model,
            runs=len(removed),
            dry_run=dry_run,
            older_than=older_than.isoformat(),
        )
    return {"runs_pruned": sum(by_model.values()), "pruned_by_model": by_model}


def _models() -> list[str]:
    cfg = get_settings().openmeteo
    return [m.strip() for m in cfg.run_archive_models.split(",") if m.strip()]


async def run(
    *,
    base_url: str | None = None,
    lookback_hours: int | None = None,
    prune: bool = False,
    dry_run: bool = False,
) -> int:
    if prune:
        prune_runs(dry_run=dry_run)
        return 0
    counts = await archive(base_url=base_url, lookback_hours=lookback_hours)
    if counts is None:
        return 2
    return 1 if counts["runs_failed"] else 0
