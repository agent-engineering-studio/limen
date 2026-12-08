"""L'Osservatorio scientifico (#834): il tabellone delle misure per pericolo.

Pubblico e in sola lettura come la mappa. Le letture e la forma stanno in
``core.observatory``; il tabellone è in ``app_cache`` per dieci minuti.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response

from limen.api.dependencies import CacheDep, SettingsDep
from limen.core import observatory

router = APIRouter(prefix="/api/observatory", tags=["lab"])


@router.get("")
async def scoreboard(response: Response, cache: CacheDep, settings: SettingsDep) -> dict[str, Any]:
    report = await observatory.cached(
        cache, engine=settings.scoring.engine.value, mode=settings.scoring.mode.value
    )
    response.headers["Cache-Control"] = "public, max-age=300"
    return report
