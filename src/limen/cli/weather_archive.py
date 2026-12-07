"""``limen weather-archive`` — archivia le corse emesse che mancano (#855).

Chiede all'istanza Open-Meteo propria, corsa per corsa (``run=``), la pioggia
oraria delle prime ``OPENMETEO__RUN_ARCHIVE_HOURS`` ore ai nodi del reticolo
Italia a 0,25°, e la scrive sotto ``OPENMETEO__RUN_ARCHIVE_DIR``. Rieseguibile:
una corsa già completa non si richiede. Con ``--prune`` toglie le corse più
vecchie di ``OPENMETEO__RUN_ARCHIVE_RETENTION_DAYS`` (0 = tenerle tutte).

Non ripiega sull'API pubblica (ADR 0001, punto 4): senza
``OPENMETEO__FORECAST_URL`` né ``--base-url`` esce con 2.

Esce con 1 se una corsa disponibile non si è potuta leggere: un cron se ne
accorge. Una corsa non ancora pubblicata, o già uscita dal bucket, non è un
errore.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations.openmeteo import run_archive

log = get_logger(__name__)


async def run(
    *,
    base_url: str | None = None,
    lookback_hours: int | None = None,
    prune: bool = False,
    dry_run: bool = False,
) -> int:
    cfg = get_settings().openmeteo
    root = run_archive.archive_root()
    models = [m.strip() for m in cfg.run_archive_models.split(",") if m.strip()]
    now = datetime.now(UTC)

    if prune:
        if cfg.run_archive_retention_days == 0:
            log.info("run_archive.prune_skipped", reason="retention_days=0, si tiene tutto")
        else:
            older_than = now - timedelta(days=cfg.run_archive_retention_days)
            for model in models:
                removed = run_archive.prune(root, model, older_than=older_than, dry_run=dry_run)
                log.info(
                    "run_archive.pruned",
                    model=model,
                    runs=len(removed),
                    dry_run=dry_run,
                    older_than=older_than.isoformat(),
                )
        return 0

    url = f"{base_url.rstrip('/')}/v1/forecast" if base_url else cfg.forecast_url
    if not url:
        log.error(
            "run_archive.no_instance",
            detail="serve OPENMETEO__FORECAST_URL o --base-url: l'API pubblica non è un ripiego",
        )
        return 2
    outcomes = await run_archive.archive_runs(
        url=url,
        root=root,
        models=models,
        nodes=run_archive.grid_nodes(),
        hours=cfg.run_archive_hours,
        lookback_hours=lookback_hours or cfg.run_archive_lookback_hours,
        now=now,
    )
    counts = Counter(o.status for o in outcomes)
    log.info(
        "run_archive.done",
        root=str(root),
        url=url,
        nodes_added=sum(o.nodes_added for o in outcomes),
        **dict(counts),
    )
    return 1 if counts["degraded"] else 0
