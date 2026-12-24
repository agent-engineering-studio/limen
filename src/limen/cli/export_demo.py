"""``limen export-demo`` — la fotografia dei dati per la demo statica."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import httpx
from fastapi import FastAPI

from limen.api.dependencies import AppDependencies
from limen.api.main import build_app_with_deps
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import get_pool, lifespan_pool
from limen.demo.contratto import CampoNonDichiaratoError, carica_contratto
from limen.demo.esporta import EsportazioneError, ScriviTile, esporta
from limen.demo.risposte import CacheAssente
from limen.lab_api import rest

log = get_logger(__name__)


def _cliente(app: FastAPI) -> httpx.AsyncClient:
    # Un errore dell'app diventa un 500, e l'esportatore dice quale richiesta.
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://demo", timeout=None)


def _peso_per_cartella(data: Path) -> list[tuple[str, int]]:
    pesi: Counter[str] = Counter()
    for file in data.rglob("*"):
        if file.is_file():
            parti = file.relative_to(data).parts[:-1]
            pesi["/".join(parti[:2]) or "."] += file.stat().st_size
    return pesi.most_common(5)


async def run(output: Path, *, aoi: Sequence[str] | None, senza_tile: bool) -> int:
    inizio = time.monotonic()
    settings = get_settings()
    # Nessuna traccia verso un collettore: l'esportazione non esce dalla macchina.
    settings = settings.model_copy(
        update={"api": settings.api.model_copy(update={"otel_otlp_endpoint": None})}
    )
    # Segnaposto: il tech lead collega qui limen.demo.tile.scrivi_tile (compito 3).
    scrivi_tile: ScriviTile | None = None
    tile = None if senza_tile else scrivi_tile

    async with lifespan_pool():
        deps = replace(
            await AppDependencies.build(pool=get_pool(), settings=settings),
            cache=CacheAssente(),
        )
        app = build_app_with_deps(deps)
        app.state.deps = deps
        app.state.ready = True
        lab_app = FastAPI()
        lab_app.include_router(rest.router)
        try:
            async with _cliente(app) as client, _cliente(lab_app) as lab:
                manifest = await esporta(output, aoi=aoi, client=client, lab=lab, tile=tile)
        except (EsportazioneError, CampoNonDichiaratoError) as exc:
            log.error("demo.export.fallita", error=str(exc), error_type=type(exc).__name__)
            return 1

    data = output / "data"
    log.info(
        "demo.export.fatta",
        file=sum(1 for f in data.rglob("*") if f.is_file()),
        celle=manifest.celle.totale,
        celle_complete=manifest.celle.complete,
        celle_non_misurate=manifest.celle.non_misurate,
        byte=manifest.byte_totali,
        durata_s=round(time.monotonic() - inizio, 1),
    )
    tetto_mb = carica_contratto().tetto_mb
    if manifest.byte_totali > tetto_mb * 1024 * 1024:
        log.error(
            "demo.export.oltre_il_tetto",
            byte=manifest.byte_totali,
            tetto_mb=tetto_mb,
            cartelle_piu_pesanti=_peso_per_cartella(data),
        )
        return 1
    return 0
