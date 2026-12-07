"""«Salute delle sorgenti» (#842): ogni fonte esterna, cosa alimenta, e quante
celle e quanti comuni sono oggi «non misurati» per pericolo.

Pubblico e in sola lettura come la mappa. Nessuna logica qui: i dati stanno in
``salute_repo``, le regole in ``core.salute``.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter

from limen.api.schemas import HazardCoverageItem, SourceHealthItem, SourcesHealthResponse
from limen.core import salute as rules
from limen.data.repos import salute_repo

router = APIRouter(prefix="/api/sources", tags=["sources"])


@router.get("/health", response_model=SourcesHealthResponse)
async def health() -> SourcesHealthResponse:
    sources, coverage = rules.sources_report(
        await salute_repo.fonti(),
        await salute_repo.misurate(),
        await salute_repo.comuni_misurati(),
    )
    return SourcesHealthResponse(
        sources=[SourceHealthItem.model_validate(asdict(s)) for s in sources],
        coverage=[HazardCoverageItem.model_validate(asdict(c)) for c in coverage],
    )
