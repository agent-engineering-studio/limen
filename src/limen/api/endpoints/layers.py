"""Il catalogo dei livelli della mappa (#844): copertura e freschezza.

Pubblico e in sola lettura come la mappa. La logica sta in
``core.layer_catalogue``; la copertura è in ``app_cache`` per un quarto d'ora.
Con ``?istat=`` la copertura di un solo comune, per le schede del workspace
territoriale (#848).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from limen.api.dependencies import CacheDep
from limen.api.schemas import ComuneLayersCoverageResponse, LayersCoverageResponse
from limen.core import layer_catalogue

router = APIRouter(prefix="/api/layers", tags=["layers"])


@router.get(
    "/coverage",
    response_model=LayersCoverageResponse | ComuneLayersCoverageResponse,
)
async def coverage(
    response: Response,
    cache: CacheDep,
    istat: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
) -> LayersCoverageResponse | ComuneLayersCoverageResponse:
    if istat is not None:
        comune = await layer_catalogue.cached_comune(cache, istat)
        if comune is None:
            raise HTTPException(status_code=404, detail="comune non trovato")
        response.headers["Cache-Control"] = "public, max-age=300"
        return ComuneLayersCoverageResponse.model_validate(comune)
    report = await layer_catalogue.cached(cache)
    response.headers["Cache-Control"] = "public, max-age=300"
    return LayersCoverageResponse.model_validate(report)
