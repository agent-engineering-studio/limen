"""«Salute delle sorgenti» (#842): ogni fonte esterna, cosa alimenta, e quante
celle e quanti comuni sono oggi «non misurati» per pericolo — per tutta
l'Italia o, con ``region``, per una regione. Accanto, l'ultimo canary meteo
del notturno: quali consumatori hanno ricevuto dati (#862).

Pubblico e in sola lettura come la mappa. Nessuna logica qui: i dati stanno in
``salute_repo``, le regole in ``core.salute``.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query

from limen.api.jobs.ids import JOB_NIGHTLY
from limen.api.jobs.weather_batch import SCOPE_PREFIX
from limen.api.schemas import (
    CanaryConsumersItem,
    HazardCoverageItem,
    SourceHealthItem,
    SourcesHealthResponse,
)
from limen.core import salute as rules
from limen.data.repos import job_runs_repo, salute_repo

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/health", response_model=SourcesHealthResponse)
async def health(
    region: Annotated[str | None, Query(max_length=64, pattern=r"^[a-z0-9-]+$")] = None,
) -> SourcesHealthResponse:
    sources, coverage = rules.sources_report(
        await salute_repo.fonti(),
        await salute_repo.misurate(region),
        await salute_repo.comuni_misurati(region),
        now=datetime.now(UTC),
    )
    canary = rules.weather_consumers(
        await job_runs_repo.latest_in_scope(JOB_NIGHTLY, f"{SCOPE_PREFIX}canary")
    )
    return SourcesHealthResponse(
        region=region,
        sources=[SourceHealthItem.model_validate(asdict(s)) for s in sources],
        coverage=[HazardCoverageItem.model_validate(asdict(c)) for c in coverage],
        weather_consumers=(CanaryConsumersItem.model_validate(asdict(canary)) if canary else None),
    )
