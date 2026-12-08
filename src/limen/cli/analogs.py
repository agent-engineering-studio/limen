"""``limen analogs`` — gli analoghi storici di un comune o di una cella (#829). JSON su stdout.

    limen analogs --hazard landslide --istat 077014 --at 2026-10-10T15:00+02:00
    limen analogs --hazard wildfire --cell 'it-basilicata|12|40' --purpose calibration \\
        --catalogue reports/catalogo_verita_<impronta>.csv.gz

La verità è il catalogo della #825: letto dal database come ``limen
catalogo-verita`` (default), o da un catalogo congelato (``--catalogue``), la
cui impronta finisce nel JSON. Le regole contro il leakage e i pesi sono in
``limen.core.analogs`` e ``config/analogs.yaml``.

Misura soltanto: non scrive nel database e non tocca nessun punteggio.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from limen.cli.catalogo_verita import leggi_csv_gz
from limen.core import analogs as an
from limen.core.catalogo_verita import Evento, configurazione, impronta
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import build_catalogue
from limen.data.db import lifespan_pool
from limen.data.repos import analogs_repo, catalogo_verita_repo

log = get_logger(__name__)

_NOTA = (
    "Consiglio, non punteggio: episodi verificati simili per luogo, stagione, innesco e "
    "terreno, tutti anteriori all'istante meno l'embargo. La somiglianza non è una causa."
)


def build_subparser(top: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = top.add_parser(
        "analogs",
        help="past verified episodes most similar to a comune or cell (JSON, read-only, #829)",
    )
    p.add_argument("--hazard", required=True, choices=[h.value for h in HazardType])
    dove = p.add_mutually_exclusive_group(required=True)
    dove.add_argument("--istat", help="ISTAT code of the comune")
    dove.add_argument("--cell", help="grid cell id")
    p.add_argument("--at", help="reference time with its offset (default: now)")
    p.add_argument("--k", type=int, help="how many analogs (default: k_default in analogs.yaml)")
    p.add_argument(
        "--purpose",
        choices=["calibration", "test", "operational"],
        default="operational",
        help="calibration keeps only calibration-period episodes",
    )
    p.add_argument(
        "--exclude-episode",
        action="append",
        default=[],
        help="episode id to leave out entirely (repeatable)",
    )
    p.add_argument("--catalogue", help="frozen catalogue (.csv.gz from limen catalogo-verita)")


def _r(x: float | None, n: int = 3) -> float | None:
    return None if x is None else round(x, n)


def _place(p: an.Place) -> dict[str, Any]:
    return {
        "istat": p.istat,
        "region": p.region,
        "lon": _r(p.lon, 5),
        "lat": _r(p.lat, 5),
        "static": _r(p.static),
    }


def _sig(s: an.Signature | None) -> dict[str, float | None] | None:
    return None if s is None else {k: _r(v, 1) for k, v in asdict(s).items()}


def report(
    *,
    query: an.Query,
    cell: str | None,
    purpose: an.Purpose,
    cfg: an.AnalogsConfig,
    catalogue: dict[str, Any],
    exclusions: an.Exclusions,
    candidates: int,
    shortlisted: int,
    analogs: Sequence[an.Analog],
) -> dict[str, Any]:
    """Pure: il JSON della risposta."""
    h = cfg.hazards[query.hazard]
    return {
        "advisory": True,
        "note": _NOTA,
        "config_version": cfg.version,
        "catalogue": catalogue,
        "query": {
            "hazard": query.hazard.value,
            "at": query.at.isoformat(),
            "purpose": purpose,
            "cell": cell,
            "place": _place(query.place),
            "signature": _sig(query.signature),
            "reading_day": an.last_reading_day(query.at, cfg.trigger).isoformat(),
            "cutoff": an.cutoff(query.at, h).isoformat(),
            "embargo_hours": h.embargo_hours,
        },
        "exclusions": asdict(exclusions),
        "candidates": candidates,
        "shortlisted": shortlisted,
        "analogs": [
            {
                "rank": i,
                "episode": a.event.episodio,
                "period": a.event.periodo,
                "when": a.event.quando.isoformat(),
                "place": _place(a.place),
                "source": a.event.fonte,
                "sources": list(a.event.fonti),
                "key": a.event.chiave,
                "precision_time": a.event.precisione_ora,
                "precision_place": a.event.precisione_luogo,
                "distance_km": _r(a.distance_km, 1),
                "season_gap_days": _r(a.season_gap_days, 1),
                "signature": _sig(a.signature),
                "terms": {k: _r(v) for k, v in a.terms.items()},
                "weight_coverage": _r(a.weight_coverage),
                "dissimilarity": _r(a.dissimilarity, 4),
            }
            for i, a in enumerate(analogs, start=1)
        ],
    }


async def _catalogo(percorso: str | None) -> tuple[list[Evento], dict[str, Any]]:
    cfg = configurazione()
    if percorso:
        eventi = leggi_csv_gz(Path(percorso).read_bytes())
        sorgente = str(percorso)
    else:
        lettura = await catalogo_verita_repo.leggi()
        eventi = build_catalogue(lettura.segnalazioni, cfg, corrections=lettura.corrections)
        sorgente = "database"
    return eventi, {"source": sorgente, "fingerprint": impronta(eventi, cfg), "events": len(eventi)}


def _istante(testo: str | None) -> datetime:
    if not testo:
        return datetime.now(UTC)
    t = datetime.fromisoformat(testo)
    if t.tzinfo is None:
        raise ValueError("--at needs an offset, e.g. 2026-10-10T15:00+02:00")
    return t.astimezone(UTC)


async def run(args: argparse.Namespace) -> int:
    cfg = an.config()
    hazard = HazardType(args.hazard)
    h = cfg.hazards[hazard]
    purpose: an.Purpose = args.purpose
    try:
        at = _istante(args.at)
    except ValueError as exc:
        log.error("analogs.parametri", error=str(exc))
        return 2
    k = args.k or cfg.k_default
    async with lifespan_pool():
        if args.cell:
            luogo = await analogs_repo.cell_place(args.cell, h.static)
        else:
            luogo = (await analogs_repo.comune_places([args.istat], h.static)).get(args.istat)
        if luogo is None:
            log.error("analogs.luogo_sconosciuto", istat=args.istat, cell=args.cell)
            return 2
        eventi, catalogo = await _catalogo(args.catalogue)
        ammessi, ex = an.eligible(
            eventi,
            hazard=hazard,
            at=at,
            purpose=purpose,
            h=h,
            exclude_episodes=args.exclude_episode,
        )
        luoghi = await analogs_repo.comune_places([e.istat for e in ammessi], h.static)
        (firma,) = await analogs_repo.signatures(
            [(luogo.lon, luogo.lat, an.last_reading_day(at, cfg.trigger))], cfg.trigger
        )
        query = an.Query(hazard=hazard, at=at, place=luogo, signature=firma)
        candidati = an.located(ammessi, luoghi, query, h, ex)
        scelti = an.shortlist(candidati, query, h, cfg.pool)
        firme = await analogs_repo.signatures(
            [
                (c.place.lon, c.place.lat, an.last_reading_day(c.event.quando, cfg.trigger))
                for c in scelti
            ],
            cfg.trigger,
        )
    analoghi = an.rank(
        scelti,
        firme,
        query,
        cfg,
        k,
        ex,
    )
    corpo = report(
        query=query,
        cell=args.cell,
        purpose=purpose,
        cfg=cfg,
        catalogue=catalogo,
        exclusions=ex,
        candidates=len(candidati),
        shortlisted=len(scelti),
        analogs=analoghi,
    )
    sys.stdout.write(json.dumps(corpo, ensure_ascii=False) + "\n")
    log.info("analogs.done", hazard=hazard.value, analogs=len(analoghi), candidates=len(candidati))
    return 0


__all__ = ["build_subparser", "report", "run"]
