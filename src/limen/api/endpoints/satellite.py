"""Le foto Sentinel già salvate, in sola lettura: niente qui parla con Copernicus."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from limen.api.dependencies import DepsDep
from limen.core.logging import get_logger
from limen.data import satellite_images as archivio

log = get_logger(__name__)

router = APIRouter(tags=["satellite"])


@router.get("/api/satellite/images")
async def satellite_images(response: Response, deps: DepsDep) -> dict[str, Any]:
    """Le serie salvate. ``available: false`` = archivio illeggibile, non «nessuna foto»."""
    try:
        serie = await archivio.elenca(deps.object_store)
    except Exception as exc:  # ogni backend ha i suoi errori: qui si degrada sempre
        log.warning("integration.degraded", source="satellite_images", error=str(exc))
        response.headers["Cache-Control"] = "no-store"
        return {"available": False, "sets": []}
    response.headers["Cache-Control"] = "public, max-age=60"
    return {"available": True, "sets": [s.model_dump(mode="json") for s in serie]}


@router.get("/api/satellite/images/{set_id}/{file}", response_class=Response)
async def satellite_image(set_id: str, file: str, deps: DepsDep) -> Response:
    try:
        dati = await archivio.leggi_foto(deps.object_store, set_id, file)
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "foto sconosciuta") from exc
    return Response(
        dati, media_type="image/webp", headers={"Cache-Control": "public, max-age=3600"}
    )
