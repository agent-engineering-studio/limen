"""L'allerta pubblica per comune, in sola lettura (#884).

Il passaggio sulla tabella `comune_alerts`: la regola e i numeri li ha
calcolati limen-core. Un comune senza riga per il giorno e l'orizzonte chiesti
non compare, e chi legge lo deve tenere per «non misurato», mai per calmo; una
riga con `alert` nullo è «non misurato» dichiarato. Con `measured_now` falso e
`alert` nullo il comune era calmo nelle ore misurate ma l'ultimo sweep non lo
ha misurato: «non misurato adesso», mai «nessuna allerta».

La risposta porta `alert_level` (`ALERT__LEVEL`): solo con `comune` queste
righe sono l'allerta pubblica. Con `cell` sono un'informazione, e chi le
mostra non le chiama allerta (R34).
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel

from limen.api.dependencies import SettingsDep
from limen.core.comune_alerts import staleness_limit
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos import comune_alerts_repo
from limen.notifications.comune_payload import level_of

router = APIRouter(tags=["comuni"])

_HORIZONS = (0, 24, 48, 72)


class ComuneAlertItem(BaseModel):
    istat_code: str
    name: str
    aoi_id: str
    lon: float | None
    lat: float | None
    value: float | None
    cutoff: float | None
    #: `None` = non misurato (mai «nessuna allerta»).
    alert: bool | None
    #: Se l'ultimo sweep del giorno (o l'ultima corsa) l'ha misurato; `None` senza riga.
    measured_now: bool | None
    #: La classe del valore coi tagli del pericolo (YAML); `None` se non misurato.
    level: str | None


class ComuneAlertsResponse(BaseModel):
    hazard: HazardType
    horizon_h: int
    #: `ALERT__LEVEL`: con `comune` l'allerta pubblica è questa; con `cell` le
    #: righe sono informative («sopra la soglia di riferimento») e la SPA non
    #: deve scrivere «In allerta» (R34).
    alert_level: Literal["cell", "comune"]
    #: Il giorno italiano delle righe; `None` se per l'orizzonte non c'è ancora nulla.
    day: date | None
    items: list[ComuneAlertItem]


@router.get("/api/comuni/alerts", response_model=ComuneAlertsResponse)
async def comune_alerts(
    response: Response,
    settings: SettingsDep,
    hazard: HazardType = DEFAULT_HAZARD,
    horizon: int = Query(0, description="0 = osservato oggi; 24, 48, 72 = previsione."),
    aoi: str | None = None,
    only_alerting: bool = Query(False, description="Solo i comuni con allerta vera."),
) -> ComuneAlertsResponse:
    if horizon not in _HORIZONS:
        raise HTTPException(status_code=422, detail="horizon deve essere 0, 24, 48 o 72")
    day, rows = await comune_alerts_repo.fetch_alerts(
        hazard,
        horizon,
        aoi_id=aoi,
        only_alerting=only_alerting,
        max_staleness=staleness_limit(hazard),
    )
    response.headers["Cache-Control"] = "public, max-age=60"
    return ComuneAlertsResponse(
        hazard=hazard,
        horizon_h=horizon,
        alert_level=settings.alert.level,
        day=day,
        items=[
            ComuneAlertItem(
                istat_code=r.istat_code,
                name=r.name,
                aoi_id=r.aoi_id,
                lon=r.lon,
                lat=r.lat,
                value=r.value,
                cutoff=r.cutoff,
                alert=r.alert,
                measured_now=r.measured_now,
                level=(
                    None if r.value is None or r.alert is None else level_of(r.value, hazard).value
                ),
            )
            for r in rows
        ],
    )
