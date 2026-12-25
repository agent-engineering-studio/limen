"""``limen bulletin-check ISTAT PERICOLO QUANDO`` — un evento accanto alle due
previsioni del giorno prima, Limen e il bollettino DPC, come JSON su stdout.

Il bollettino si legge dall'archivio ufficiale e non da ``dpc_allerte``: lì
quello del giorno stesso sostituisce quello del giorno prima. Non scrive niente.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta

from limen.core.confronto_bollettino import confronta, giorno_italiano
from limen.core.models.hazard import HazardType
from limen.data.db import lifespan_pool
from limen.data.repos import comune_alerts_repo
from limen.integrations._http import SharedHttpClient
from limen.integrations.dpc import bollettini


async def run(istat: str, pericolo: str, quando: str) -> int:
    evento_at = datetime.fromisoformat(quando)
    if evento_at.tzinfo is None:
        raise SystemExit("l'ora dell'evento vuole il fuso: 2026-10-10T15:00+02:00")
    comuni = sorted({c.strip() for c in istat.split(",") if c.strip()})
    hazard = HazardType(pericolo)
    giorno = giorno_italiano(evento_at)
    async with lifespan_pool():
        previsioni = await comune_alerts_repo.previsione_del_giorno_prima(hazard, giorno, comuni)
    if ignoti := set(comuni) - {p.istat for p in previsioni}:
        raise SystemExit(f"comuni sconosciuti: {', '.join(sorted(ignoti))}")
    bollettino = None
    if hazard is not HazardType.WILDFIRE:
        try:
            bollettino = await bollettini.del_giorno(giorno - timedelta(days=1))
        finally:
            await SharedHttpClient.aclose()
    esito = confronta(hazard, evento_at, previsioni, bollettino)
    sys.stdout.write(json.dumps(esito, ensure_ascii=False) + "\n")
    return 0
