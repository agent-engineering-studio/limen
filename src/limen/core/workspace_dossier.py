"""Il dossier PDF di un insieme di comuni del workspace (#848).

Raccoglie, in sola lettura, quello che la pagina del dossier mostra — il
comune con le classi per pericolo, l'ultima corsa previsionale archiviata,
la copertura dei dati, il confine — e lo passa a ``report.dossier_pdf``.
Come il rapporto delle regioni, il PDF non si mette in cache: lo sono già
le letture pesanti (copertura e confini, in ``app_cache``).

Una lettura secondaria che fallisce (corse, copertura, confini) degrada a
«non letta» nel PDF, mai a un errore né a un valore calmo.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from limen import __version__
from limen.config.settings import Settings
from limen.core import comuni_boundaries, layer_catalogue
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import aoi_repo, comune_risk, forecast_runs_repo
from limen.report.dossier_pdf import dossier_pdf

log = get_logger(__name__)

#: Quanti comuni in un dossier: quelli che il workspace può fissare.
MAX_CODES = 12
#: L'ordine della pagina del workspace.
HAZARDS: tuple[HazardType, ...] = (HazardType.LANDSLIDE, HazardType.FLOOD, HazardType.WILDFIRE)

_CLASS_KEYS = {
    "None": "none",
    "Low": "low",
    "Moderate": "moderate",
    "High": "high",
    "VeryHigh": "very_high",
}


def class_ranges(hazard: HazardType) -> dict[str, tuple[float, float]]:
    """L'intervallo di punteggio di ogni classe, dallo YAML del pericolo."""
    classes = load_hazard_thresholds(hazard).classes
    return {
        level: (getattr(classes, key).lo, getattr(classes, key).hi)
        for level, key in _CLASS_KEYS.items()
    }


async def _latest_run(
    istat_code: str, hazard: HazardType, settings: Settings, now: datetime
) -> dict[str, Any] | None:
    try:
        runs = await forecast_runs_repo.forecast_runs(
            hazard=hazard.value,
            ore_utc=settings.scheduler.forecast_cells_hours_utc,
            minuto=settings.scheduler.forecast_cells_minute,
            adesso=now,
            istat_code=istat_code,
        )
    except Exception as exc:
        log.warning("integration.degraded", label="workspace.dossier.runs", error=str(exc))
        return None
    found: list[dict[str, Any]] = runs["runs"]
    return found[0] if found else None


async def _boundaries(
    cache: DistributedCache, codes: list[str], tolerance_m: int
) -> dict[str, dict[str, Any]]:
    try:
        collection = await comuni_boundaries.cached_boundaries(
            cache, codes, tolerance_m=tolerance_m
        )
    except Exception as exc:
        log.warning("integration.degraded", label="workspace.dossier.boundaries", error=str(exc))
        return {}
    return {f["properties"]["istat_code"]: f["geometry"] for f in collection["features"]}


async def _coverage(cache: DistributedCache, istat_code: str) -> dict[str, Any] | None:
    try:
        return await layer_catalogue.cached_comune(cache, istat_code)
    except Exception as exc:
        log.warning("integration.degraded", label="workspace.dossier.coverage", error=str(exc))
        return None


async def collect(
    cache: DistributedCache, settings: Settings, istat_codes: list[str], *, now: datetime
) -> list[dict[str, Any]]:
    """Una voce per codice, nell'ordine dato; ``found`` falso per un codice
    che non esiste."""
    codes = list(dict.fromkeys(istat_codes))
    boundaries = await _boundaries(cache, codes, settings.api.boundary_tolerance_m)
    entries: list[dict[str, Any]] = []
    for code in codes:
        detail = await comune_risk.comune_detail(code)
        if detail is None:
            entries.append({"istat_code": code, "name": code, "found": False})
            continue
        c = detail["comune"]
        computed = [str(cell["computed_at"]) for cell in detail["cells"]]
        entries.append(
            {
                "istat_code": code,
                "name": c["name"],
                "aoi_id": c["aoi_id"],
                "region": c["aoi_id"],
                "found": True,
                "hazards": c["hazards"],
                "computed_at": max(computed) if computed else None,
                "forecast": {h.value: await _latest_run(code, h, settings, now) for h in HAZARDS},
                "coverage": await _coverage(cache, code),
                "boundary": boundaries.get(code),
            }
        )
    names = await aoi_repo.aoi_names(sorted({e["aoi_id"] for e in entries if e["found"]}))
    for e in entries:
        if e["found"]:
            e["region"] = names.get(e["aoi_id"], e["aoi_id"])
    return entries


async def build_pdf(
    cache: DistributedCache, settings: Settings, istat_codes: list[str], *, now: datetime
) -> bytes | None:
    """Il PDF del dossier; ``None`` se nessuno dei codici è un comune."""
    entries = await collect(cache, settings, istat_codes, now=now)
    if not any(e["found"] for e in entries):
        return None
    return dossier_pdf(
        entries,
        pericoli=[h.value for h in HAZARDS],
        intervalli={h.value: class_ranges(h) for h in HAZARDS},
        generato=now,
        versione=__version__,
    )


__all__ = ["HAZARDS", "MAX_CODES", "build_pdf", "class_ranges", "collect"]
