"""``limen imperviousness-fetch`` — scarica il raster CLMS del suolo sigillato.

Con l'account WEkEO gratuito nel `.env` scarica il 2024; senza, il 2018 dal
servizio aperto dell'EEA (che a dicembre 2026 non risponde). Senza il file
`imperviousness_norm` resta NULL e la pioggia non pesa di più sul costruito.

Idempotente: con il file già presente non scarica niente. ``LIMEN_IMPERVIOUSNESS_FORCE=1``
per rifarlo, ``LIMEN_IMPERVIOUSNESS_DEST`` per scriverlo altrove. Per passare dal
2018 al 2024: account nel `.env` e ``LIMEN_IMPERVIOUSNESS_DEST`` su
``$DATA_ROOT/sealing/clms_imd_2024/imd_2024_100m.tif``. Cambia i punteggi alluvione.

Dopo, `LIMEN_IMPERVIOUSNESS_RASTER` va puntato sul file e
``limen bootstrap-static`` riempie le celle: il comando lo stampa, non lo
scrive nell'ambiente, perché nessun comando qui modifica il `.env`.
"""

from __future__ import annotations

import os

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.integrations.imperviousness.fetch import (
    IMPERVIOUSNESS_FORCE_ENV,
    fetch_imperviousness,
)
from limen.integrations.imperviousness.sync_job import IMPERVIOUSNESS_RASTER_ENV
from limen.integrations.wekeo import WekeoError

log = get_logger(__name__)


async def run() -> int:
    settings = get_settings()
    force = os.environ.get(IMPERVIOUSNESS_FORCE_ENV, "").strip().lower() in {"1", "true", "yes"}

    async with lifespan_pool(settings.db):
        try:
            path = await fetch_imperviousness(force=force)
        except WekeoError as exc:
            log.error("imperviousness_fetch.wekeo_failed", error=str(exc))
            return 1

    if path is None:
        log.error(
            "imperviousness_fetch.no_aoi",
            hint="esegui prima `limen seed`: il riquadro da scaricare viene dalle AOI",
        )
        return 1

    log.info(
        "imperviousness_fetch.done",
        path=str(path),
        next_step=f"{IMPERVIOUSNESS_RASTER_ENV}={path} e poi `limen bootstrap-static`",
    )
    return 0


__all__ = ["run"]
