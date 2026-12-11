"""La situazione di un comune, di una cella o di una regione: il contratto in sola
lettura per OpenDecision (#768, #618).

Solo il passaggio: la situazione la compone :mod:`limen.core.situation` dai
repo (quella di una regione passa da ``app_cache``), lo schema è quello del
modello e il CAP lo costruisce
:mod:`limen.core.standard.cap` dalla situazione. Niente si invia: il CAP si
restituisce a chi lo chiede.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Path, Response

from limen.api.dependencies import DepsDep
from limen.core import situation as situation_core
from limen.core.standard import cap

router = APIRouter(tags=["situation"])


def _found(
    situation: situation_core.Situation | None, response: Response, what: str
) -> situation_core.Situation:
    if situation is None:
        raise HTTPException(status_code=404, detail=f"{what} non trovato")
    response.headers["Cache-Control"] = "public, max-age=300"
    return situation


@router.get("/api/situation/schema", summary="Lo schema JSON di limen.situation")
async def situation_schema(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=3600"
    return situation_core.situation_schema()


@router.get(
    "/api/situation/cell/{cell_id}",
    response_model=situation_core.Situation,
    summary="La situazione di una cella da 1 km: classi, previsione a 72 h, fonti",
)
async def get_cell_situation(
    response: Response,
    deps: DepsDep,
    cell_id: str = Path(pattern=situation_core.ID_PATTERNS["cell"]),
) -> situation_core.Situation:
    situation = await situation_core.load_area_situation("cell", cell_id, settings=deps.settings)
    return _found(situation, response, "cella")


@router.get(
    "/api/situation/aoi/{aoi_id}",
    response_model=situation_core.Situation,
    summary="La situazione di una regione: classi, previsione a 72 h, fonti",
)
async def get_aoi_situation(
    response: Response,
    deps: DepsDep,
    aoi_id: str = Path(pattern=situation_core.ID_PATTERNS["aoi"]),
) -> situation_core.Situation:
    situation = await situation_core.cached_aoi_situation(
        deps.cache, aoi_id, settings=deps.settings
    )
    return _found(situation, response, "regione")


@router.get(
    "/api/situation/cap/{kind}/{object_id}",
    response_class=Response,
    summary="La situazione come messaggio CAP 1.2 (Exercise: restituito, mai inviato)",
)
async def get_situation_cap(
    deps: DepsDep,
    kind: Literal["comune", "cell", "aoi"],
    object_id: str = Path(max_length=200),
) -> Response:
    situation = await situation_core.load_object_situation(
        kind, object_id, settings=deps.settings, cache=deps.cache
    )
    if situation is None:
        raise HTTPException(status_code=404, detail="oggetto non trovato")
    return Response(
        cap.messaggio_situazione(situation),
        media_type=cap.MEDIA_TYPE,
        headers={"Cache-Control": "public, max-age=300"},
    )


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
    return _found(situation, response, "comune")
