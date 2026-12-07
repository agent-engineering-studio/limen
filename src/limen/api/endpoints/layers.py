"""Il catalogo dei livelli della mappa (#844): copertura e freschezza.

Pubblico e in sola lettura come la mappa. La logica sta in
``core.layer_catalogue``; la copertura è in ``app_cache`` per un quarto d'ora.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from limen.api.dependencies import CacheDep
from limen.api.schemas import LayersCoverageResponse
from limen.core import layer_catalogue

router = APIRouter(prefix="/api/layers", tags=["layers"])


@router.get("/coverage", response_model=LayersCoverageResponse)
async def coverage(response: Response, cache: CacheDep) -> LayersCoverageResponse:
    report = await layer_catalogue.cached(cache)
    response.headers["Cache-Control"] = "public, max-age=300"
    return LayersCoverageResponse.model_validate(report)
