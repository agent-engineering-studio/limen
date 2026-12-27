"""Le analisi satellitari chieste a TerraMind dopo un'alluvione o un incendio (#1052).

Limen tiene solo la richiesta e l'esito che il servizio in ``satellite/`` restituisce. Non
entrano in un punteggio, in un'allerta, nelle tabelle di verità né nel sito pubblico.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from limen.core.models.hazard import HazardType

ID_ANALISI = re.compile(r"^(flood|wildfire)-\d{6}-\d{12}$")
#: Per le frane non esiste un modello misurato: restano le foto.
PERICOLI = frozenset({HazardType.FLOOD, HazardType.WILDFIRE})

Motivo = Literal[
    "not_yet",
    "no_pass",
    "cloudy",
    "no_permanent_water_map",
    "interrupted",
    "timeout",
    "no_credentials",
    "weights",
    "units",
    "source_unavailable",
    "failed",
    "service_off",
]


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class Immagine(_Rigido):
    kind: Literal["radar", "optical"]
    moment: Literal["month_before", "before", "after"]
    satellite: str
    acquired_at: AwareDatetime
    hours_from_event: float


class Esito(_Rigido):
    """Uno di tre: osservato, non osservato, non eseguito. Mai uno zero senza osservazione."""

    outcome: Literal["observed", "not_observed", "not_run"]
    reason: Motivo | None = None
    event_km2: float | None = Field(default=None, ge=0)
    area_km2: float | None = None
    visible_pct: float | None = Field(default=None, ge=0, le=100)
    images: list[Immagine] = []
    model: str | None = None
    revision: str | None = None
    credit: str | None = None
    caution: str | None = None
    units: float | None = None
    seconds: float = 0.0

    @model_validator(mode="after")
    def _onesto(self) -> Self:
        if (self.outcome == "observed") != (self.event_km2 is not None):
            raise ValueError("i km² ci sono solo se l'evento è stato osservato")
        if (self.outcome == "observed") == (self.reason is not None):
            raise ValueError("ogni altro esito dice perché")
        return self


class Analisi(_Rigido):
    """Una richiesta e, quando c'è, il suo esito."""

    id: Annotated[str, Field(pattern=ID_ANALISI.pattern)]
    istat_code: str
    name: str
    hazard: HazardType
    event_at: AwareDatetime
    started_at: AwareDatetime
    bounds: tuple[float, float, float, float]
    result: Esito | None = None


def id_analisi(evento: datetime, istat: str, hazard: HazardType) -> str:
    return f"{hazard.value}-{istat}-{evento.astimezone(UTC):%Y%m%d%H%M}"


def non_eseguita(motivo: Motivo) -> Esito:
    return Esito(outcome="not_run", reason=motivo)
