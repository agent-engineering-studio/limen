"""Rischio per comune — classifica e dettaglio, su tutti i pericoli.

**Non è più a pericolo unico.** `mv_comune_risk` era fissata sulle frane in
SQL (migrazione 028) e questi endpoint rifiutavano qualunque altro pericolo:
scegliendo «Alluvione» metà colonna della dashboard continuava a parlare
d'altro, e la domanda che un tecnico comunale fa davvero — «il mio comune,
per tutti i pericoli» — non aveva una superficie che la rispondesse.

Dalla migrazione 051 ogni riga porta i tre pericoli affiancati. Il parametro
`hazard` applica la soglia e **ordina** la classifica su quel pericolo: la
riga mostra comunque tutti e tre, perché un comune non smette di poter
bruciare mentre si guardano le frane.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response

from limen.api.dependencies import CacheDep, DepsDep, SettingsDep
from limen.api.schemas import (
    ComuneDetailResponse,
    ComuneListResponse,
    ComuneRisk,
    EdificiSensibiliResponse,
)
from limen.core import comuni_boundaries, read_cache
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos import comune_risk, edifici_repo, forecast_runs_repo

router = APIRouter(tags=["comuni"])


@router.get("/api/comuni", response_model=ComuneListResponse)
async def list_comuni(
    aoi: str | None = None,
    limit: int = 50,
    q: str | None = Query(
        None,
        description="Cerca per nome o per codice ISTAT a sei cifre. Con una ricerca "
        "la soglia non si applica: chi cerca il proprio comune vuole vederlo anche "
        "quando è tranquillo.",
        max_length=64,
    ),
    order: Literal["now", "forecast"] = Query(
        "now",
        description="`now` ordina sull'adesso, `forecast` sul picco previsto: il "
        "secondo trova il comune che oggi è sotto soglia e domani no.",
    ),
    # Soglia e ordine su un solo pericolo; senza, su tutti.
    hazard: HazardType | None = None,
    *,
    response: Response,
    cache: CacheDep,
) -> ComuneListResponse:
    # Una volta per sweep e per parametri (`core.read_cache`): sotto il carico
    # della mappa la classifica arrivava a 14-24 s.
    read = await read_cache.cached_top_comuni(
        cache,
        aoi_id=aoi,
        limit=limit,
        query=q,
        order=order,
        hazard=hazard.value if hazard is not None else None,
        to_json=_comuni_json,
    )
    _mark_stale(response, read)
    return ComuneListResponse.model_validate(read.value)


def _comuni_json(rows: list[dict[str, Any]]) -> Any:
    return ComuneListResponse(comuni=[ComuneRisk(**r) for r in rows]).model_dump(mode="json")


def _mark_stale(response: Response, read: read_cache.CachedRead) -> None:
    """Un quadro vecchio servito perché il calcolo è fallito lo dice."""
    if read.stale:
        response.headers["X-Limen-Stale"] = "true"
        response.headers["Cache-Control"] = "no-store"


@router.get("/api/comuni/boundaries")
async def list_comuni_boundaries(
    response: Response,
    cache: CacheDep,
    settings: SettingsDep,
    istat: str = Query(
        ...,
        description=f"Codici ISTAT separati da virgole, al massimo {comuni_boundaries.MAX_CODES}.",
        pattern=rf"^\d{{6}}(,\d{{6}}){{0,{comuni_boundaries.MAX_CODES - 1}}}$",
    ),
    tolerance_m: int | None = Query(
        None,
        ge=5,
        le=500,
        description="Tolleranza della semplificazione in metri (EPSG:3035); "
        "senza, quella di `API__BOUNDARY_TOLERANCE_M`.",
    ),
) -> dict[str, Any]:
    """I confini dei comuni chiesti (#848), in EPSG:4326 e semplificati per il web."""
    collection = await comuni_boundaries.cached_boundaries(
        cache,
        istat.split(","),
        tolerance_m=tolerance_m if tolerance_m is not None else settings.api.boundary_tolerance_m,
    )
    response.headers["Cache-Control"] = "public, max-age=86400"
    return collection


@router.get("/api/comune/{istat_code}", response_model=ComuneDetailResponse)
async def get_comune(istat_code: str) -> ComuneDetailResponse:
    detail = await comune_risk.comune_detail(istat_code)
    if detail is None:
        raise HTTPException(status_code=404, detail="comune non trovato")
    return ComuneDetailResponse(comune=ComuneRisk(**detail["comune"]), cells=detail["cells"])


@router.get("/api/comune/{istat_code}/edifici-sensibili", response_model=EdificiSensibiliResponse)
async def comune_edifici_sensibili(istat_code: str, response: Response) -> EdificiSensibiliResponse:
    """Scuole, ospedali e caserme del comune e la classe delle celle in cui stanno (#1127).

    Accanto al punteggio, che non ne dipende. OpenStreetMap può essere
    incompleta, e la classe è della cella di 1 km, non dell'edificio.
    """
    dati = await edifici_repo.per_comune(istat_code)
    if dati is None:
        raise HTTPException(status_code=404, detail="comune non trovato")
    response.headers["Cache-Control"] = "public, max-age=300"
    return EdificiSensibiliResponse(**dati)


@router.get("/api/comune/{istat_code}/geometry")
async def comune_geometry(istat_code: str, response: Response) -> dict[str, object]:
    """Il confine del comune in GeoJSON, con il suo riquadro."""
    feature = await comune_risk.comune_geometry(istat_code)
    if feature is None:
        raise HTTPException(status_code=404, detail="comune non trovato")
    # I confini cambiano con un decreto, non con uno sweep.
    response.headers["Cache-Control"] = "public, max-age=86400"
    return feature


@router.get("/api/comune/{istat_code}/history")
async def comune_history(
    istat_code: str,
    response: Response,
    hours: int = Query(168, ge=1, le=720),
) -> dict[str, dict[str, list[dict[str, object]]]]:
    """L'andamento del comune: `observed` e `forecast`, una serie per pericolo.

    Sette giorni per default: è la finestra in cui un tecnico comunale
    riconosce un peggioramento, e con la scrittura sparsa della #135 sono
    poche centinaia di righe per comune.

    La previsione non ha una finestra sua: è la corsa più recente per ogni
    orizzonte (+24/+48/+72 h), con il momento a cui si riferisce già composto.
    """
    response.headers["Cache-Control"] = "public, max-age=300"
    return await comune_risk.comune_history(istat_code, hours=hours)


@router.get("/api/comune/{istat_code}/forecast-runs")
async def comune_forecast_runs(
    istat_code: str,
    response: Response,
    deps: DepsDep,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[str, Any]:
    """Le ultime corse previsionali archiviate per il comune (#843).

    Per ogni corsa: la fascia, quando ha scritto la prima riga e, per ogni
    scadenza, il momento di validità e la cella peggiore. Lo storico tiene
    solo le celle da Moderato in su: `stored` falso è «sotto Moderato o non
    archiviata», non «Basso».
    """
    response.headers["Cache-Control"] = "public, max-age=300"
    cfg = deps.settings.scheduler
    return await forecast_runs_repo.forecast_runs(
        hazard=hazard.value,
        ore_utc=cfg.forecast_cells_hours_utc,
        minuto=cfg.forecast_cells_minute,
        adesso=datetime.now(UTC),
        istat_code=istat_code,
    )
