"""La situazione di un comune, il contratto in sola lettura per OpenDecision (#768).

Solo il passaggio: la situazione la compone :mod:`limen.core.situation` dai
repo, e lo schema è quello del modello.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Path, Response

from limen.api.dependencies import DepsDep
from limen.core import situation as situation_core

router = APIRouter(tags=["situation"])


@router.get("/api/situation/schema", summary="Lo schema JSON di limen.situation")
async def situation_schema(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=3600"
    return situation_core.situation_schema()


@router.get(
    "/api/situation/{istat_code}",
    response_model=situation_core.Situation,
    summary="La situazione di un comune: classi, previsione a 72 h, fonti, avvertenza",
)
async def get_situation(
    response: Response,
    deps: DepsDep,
    istat_code: str = Path(pattern=r"^\d{6}$"),
) -> situation_core.Situation:
    situation = await situation_core.load_situation(istat_code, settings=deps.settings)
    if situation is None:
        raise HTTPException(status_code=404, detail="comune non trovato")
    response.headers["Cache-Control"] = "public, max-age=300"
    return situation
