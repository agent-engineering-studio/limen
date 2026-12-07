"""Quanto è recente ogni superficie di rischio della mappa (#844).

Per pericolo: le celle dell'ultima valutazione, quante senza il dato dinamico,
l'ora dell'ultimo calcolo e quella dell'ultima previsione per cella. Una
lettura che non riesce degrada a ``{}``: il catalogo dice «non so», non
«vecchio» né «assente».
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from limen.core.logging import get_logger
from limen.data.db import acquire

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class HazardFreshness:
    assessed_cells: int
    unmeasured_cells: int
    last_assessed_at: datetime | None
    last_forecast_at: datetime | None


async def freshness() -> dict[str, HazardFreshness]:
    try:
        async with acquire() as conn:
            risk = await conn.fetch(
                """
                SELECT hazard_type::text AS hazard,
                       count(*) AS assessed,
                       count(*) FILTER (WHERE measured IS FALSE) AS unmeasured,
                       max(computed_at) AS last_at
                FROM latest_risk
                GROUP BY hazard_type
                """
            )
            forecast = await conn.fetch(
                "SELECT hazard_type::text AS hazard, max(run_at) AS run_at "
                "FROM latest_forecast GROUP BY hazard_type"
            )
    except Exception as exc:
        log.warning("integration.degraded", label="layers.freshness", error=str(exc))
        return {}
    runs = {str(r["hazard"]): r["run_at"] for r in forecast}
    out = {
        str(r["hazard"]): HazardFreshness(
            assessed_cells=int(r["assessed"]),
            unmeasured_cells=int(r["unmeasured"]),
            last_assessed_at=r["last_at"],
            last_forecast_at=runs.get(str(r["hazard"])),
        )
        for r in risk
    }
    for hazard, run_at in runs.items():
        out.setdefault(hazard, HazardFreshness(0, 0, None, run_at))
    return out


__all__ = ["HazardFreshness", "freshness"]
