"""Quanto prima Limen ha visto un evento: ``anticipo.sql`` sul database.

La stessa misura per il fact check a mano (``limen lead-time``, la skill) e per
la raccolta quotidiana (#347): una query sola, così i due non possono dare
esiti diversi per lo stesso evento.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from functools import cache
from importlib import resources
from typing import Any

from limen.api.jobs.ids import JOB_FORECAST_HISTORY, JOB_HOURLY_MONITORING
from limen.core.models.hazard import HazardType
from limen.data.db import acquire


def tolleranza_per(precisione_ora: str | None) -> int:
    """La tolleranza attorno all'evento: 24 h se l'ora è nota solo al giorno (T3)."""
    return 24 if precisione_ora == "T3" else 12


#: Il tetto della misura, sopra i 30 s del pool: è un job serale e non la
#: mappa, e a cache fredda, con gli sweep che scrivono, la query li superava
#: (13/11/2026, raccolta fermata all'ottavo evento).
ATTESA_S = 180.0


@cache
def _sql() -> str:
    return resources.files(__package__).joinpath("anticipo.sql").read_text(encoding="utf-8")


async def misura(
    *,
    comuni: list[str],
    hazard: HazardType,
    evento_at: datetime,
    tolleranza_ore: int,
    escluse: Sequence[int] = (),
) -> dict[str, Any]:
    """La misura di un evento; ``escluse`` sono corse previsionali da non contare."""
    async with acquire() as conn:
        grezzo = await conn.fetchval(
            _sql(),
            comuni,
            hazard.value,
            evento_at,
            tolleranza_ore,
            JOB_HOURLY_MONITORING,
            JOB_FORECAST_HISTORY,
            list(escluse),
            timeout=ATTESA_S,
        )
    risultato: dict[str, Any] = json.loads(grezzo)
    return risultato
