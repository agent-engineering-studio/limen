"""La pagina «Meteo» (#861): modelli in uso, corse, endpoint, consumatori.

Pubblico e in sola lettura come la mappa. Le richieste stanno in
``integrations.openmeteo.weather_status``, le regole in
``core.weather_intelligence``; il rapporto è in ``app_cache`` per un quarto
d'ora, così una pagina aperta non martella l'istanza.
"""

from __future__ import annotations

from fastapi import APIRouter, Response

from limen.api.dependencies import CacheDep
from limen.api.schemas import WeatherStatusResponse
from limen.integrations.openmeteo import weather_status

router = APIRouter(prefix="/api/weather", tags=["weather"])


@router.get("/status", response_model=WeatherStatusResponse)
async def status(response: Response, cache: CacheDep) -> WeatherStatusResponse:
    report = await weather_status.cached_report(cache)
    response.headers["Cache-Control"] = "public, max-age=300"
    return WeatherStatusResponse.model_validate(report)
