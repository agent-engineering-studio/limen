"""``limen truth-audit`` — indipendenza e qualità della verità del laboratorio (#874).

Legge in sola lettura le stesse segnalazioni di ``limen catalogo-verita`` e,
con ``config/truth_quality.yaml``, dice per ogni fonte su che cosa il motore è
stato tarato e, per pericolo e periodo, quanti episodi restano se si tolgono
le fonti tarate. Con ``LIMEN_TRUTH_MIN_QUALITY=N`` aggiunge gli episodi che
passano il filtro di qualità, da solo e insieme a quello d'indipendenza.

Scrive in ``LIMEN_REPORTS_DIR`` ``truth_audit_<impronta>.json`` e il report
``truth_audit_<data>.md`` con la provenienza. Non tocca il catalogo, le
soglie o il punteggio.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from limen.cli import provenienza
from limen.core.catalogo_verita import configurazione, impronta
from limen.core.logging import get_logger
from limen.core.truth_quality import (
    TruthFilters,
    audit_json,
    audit_markdown,
    build_catalogue,
    independence_audit,
    truth_quality,
)
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


async def run() -> int:
    cfg = configurazione()
    tq = truth_quality()
    filters = TruthFilters.from_env()
    async with lifespan_pool():
        lettura = await catalogo_verita_repo.leggi()
    if not lettura.segnalazioni:
        log.warning("truth_audit.vuoto")
        return 1
    firma = impronta(
        build_catalogue(lettura.segnalazioni, cfg, corrections=lettura.corrections), cfg
    )
    audit = independence_audit(
        lettura.segnalazioni,
        cfg,
        tq,
        min_quality=filters.min_quality,
        corrections=lettura.corrections,
    )
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    corpo = {
        **audit_json(audit, catalogue_fingerprint=firma),
        "provenienza": provenienza.provenienza(),
    }
    percorso = REPORTS_DIR / f"truth_audit_{firma[:12]}.json"
    percorso.write_text(
        json.dumps(corpo, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"truth_audit_{datetime.now(UTC).date()}.md",
        audit_markdown(audit, catalogue_fingerprint=firma),
    )
    for p in audit.periods:
        log.info(
            "truth_audit.periodo",
            hazard=p.hazard,
            periodo=p.period,
            episodi=p.episodes,
            indipendenti=p.independent_episodes,
            quota=p.independent_share,
        )
    log.info("truth_audit.done", report=str(report), json=str(percorso), impronta=firma)
    return 0


__all__ = ["run"]
