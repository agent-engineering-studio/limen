"""``limen dpc-bulletins`` — importa l'ultimo bollettino di criticità DPC.

Con ``--archive`` porta in archivio anche quelli passati (#1058), dalla vigilia
della prima previsione salvata: servono a dire che cosa si sapeva prima di un evento.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from limen.core.confronto_bollettino import giorno_italiano
from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.data.repos import comune_alerts_repo
from limen.integrations._http import SharedHttpClient
from limen.integrations.dpc.sync_bollettini import run_sync_archivio, run_sync_bollettini

log = get_logger(__name__)


async def importa_archivio(dal: date | None, al: date | None) -> dict[str, object]:
    al = al or giorno_italiano(datetime.now(UTC))
    if dal is None:
        primo = await comune_alerts_repo.primo_giorno_previsto()
        dal = (primo or al) - timedelta(days=1)
    return await run_sync_archivio(dal, al)


async def run(*, archivio: bool = False, dal: date | None = None, al: date | None = None) -> int:
    if not archivio and (dal or al):
        log.error("cli.dpc_bollettini.date_senza_archivio", serve="--archive")
        return 2
    try:
        async with lifespan_pool():
            esito = await (importa_archivio(dal, al) if archivio else run_sync_bollettini())
    finally:
        await SharedHttpClient.aclose()
    log.info("cli.dpc_bollettini.done", **esito)
    return 1 if esito.get("error") or esito.get("non_letti") else 0
