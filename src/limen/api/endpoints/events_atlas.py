"""L'atlante degli eventi verificati e delle allerte senza evento (#845).

Pubblico e in sola lettura come la mappa. Le letture e la diagnosi stanno in
``core.event_atlas``; l'atlante è in ``app_cache`` per un'ora.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response

from limen.api.dependencies import CacheDep, SettingsDep
from limen.api.schemas import EventsAtlasResponse
from limen.core import event_atlas

router = APIRouter(prefix="/api/events-atlas", tags=["verifiche"])


# exclude_unset: `eo_evidence` (#830) esce solo per gli eventi che ce l'hanno;
# gli altri campi l'atlante li scrive sempre tutti, quindi restano.
@router.get("", response_model=EventsAtlasResponse, response_model_exclude_unset=True)
async def atlas(
    response: Response,
    cache: CacheDep,
    settings: SettingsDep,
    days: Annotated[int, Query(ge=1, le=event_atlas.MAX_DAYS)] = event_atlas.DEFAULT_DAYS,
) -> EventsAtlasResponse:
    report = await event_atlas.cached_atlas(
        cache, days=days, neighbour_days=settings.scoring.assessments_retention_days
    )
    response.headers["Cache-Control"] = "public, max-age=300"
    return EventsAtlasResponse.model_validate(report)
