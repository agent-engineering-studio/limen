"""``limen forecast-acceptance`` — il collaudo delle previsioni di un pericolo (#1048).

Il protocollo, fissato prima di leggere un risultato, è ``docs/collaudo-previsioni.md``.
Sola lettura: scrive il report e le metriche in ``LIMEN_REPORTS_DIR``. Il verdetto riguarda
solo le previsioni **dal vivo**, scritte prima dell'evento; i replay del passato sono
elencati a parte e non entrano nel conto.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from limen.cli import disagreements
from limen.cli import forecast_vs_bulletin as confronto
from limen.cli.provenienza import scrivi_report
from limen.cli.quality_check import table
from limen.config.settings import get_settings
from limen.core import benchmark as bm
from limen.core import forecast_acceptance as fa
from limen.core.catalogo_verita import configurazione, periodo_di, stagione
from limen.core.confronto_bollettino import ROMA, giorno_italiano
from limen.core.failure_intelligence import DiagnosisParams, decompose
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import GIORNI_DI_RACCOLTA, assegna_episodi
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.db import lifespan_pool
from limen.data.repos import (
    comune_alerts_repo,
    esperimenti_repo,
    forecast_checks_repo,
    quality_checks_repo,
    verifiche_eventi_repo,
)
from limen.data.repos.candidati_eventi_repo import conta_testate
from limen.integrations.dpc.merging_archive import MergingArchive
from limen.integrations.openmeteo import run_archive

log = get_logger(__name__)

HAZARD_ENV = "LIMEN_ACCEPTANCE_HAZARD"
_SCORES = 200
_REPLAYS = {
    HazardType.LANDSLIDE: "backtest",
    HazardType.FLOOD: "backtest-flood",
    HazardType.WILDFIRE: "backtest-wildfire",
}
_NAMES = {
    "sources": "Ogni evento ha due fonti, rilette",
    "scores_recomputed": "I punteggi ricalcolati tornano",
    "forecast_before_event": "La previsione è scritta prima del giorno dell'evento",
    "events_not_used_to_tune": "Nessun evento è servito a tarare",
    "base_rate": "C'è il tasso di base",
    "second_count": "Un secondo conteggio dà gli stessi numeri",
    "better_than_chance": "Meglio del caso, con le date mescolate",
    "sample": "I casi bastano",
    "coverage": "Gli eventi non misurati non cambiano il verdetto",
    "hit_rate": "Eventi colti entro 72 ore",
    "alert_load": "Comuni-giorno in allerta",
}
_OUTCOMES = {"GO": "superato", "NO-GO": "non superato", "inconclusive": "non si può ancora dire"}


def outlets(sources: Any) -> int:
    """Le fonti diverse di un evento: le testate, contate come fa la raccolta (lo stesso
    articolo ricopiato vale una volta), più gli enti.

    Non per sito: gli eventi raccolti da soli hanno tutti il link di Google News, e una
    testata può avere più siti. Il sito vale solo se il nome manca.
    """
    rows = [f for f in sources if isinstance(f, dict)] if isinstance(sources, list) else []
    others = set()
    for f in rows:
        host = urlsplit(str(f.get("url") or "")).netloc.removeprefix("www.")
        if not f.get("testata") and (f.get("ente") or (host and host != "news.google.com")):
            others.add(str(f.get("ente") or host).strip().casefold())
    return conta_testate(tuple(rows)) + len(others)


async def _events(hazard: HazardType, start: date, end: date) -> list[fa.AcceptanceEvent]:
    rows = [
        v
        for v in await verifiche_eventi_repo.elenca_corrette()
        if v.hazard is hazard and v.comuni and start <= giorno_italiano(v.evento_at) < end
    ]
    regions = {r["istat_code"]: r["region"] for r in await quality_checks_repo.comuni()}
    cfg = configurazione()
    episodes = assegna_episodi(
        [(v.slug, hazard, v.evento_at, v.comuni[0], regions.get(v.comuni[0], "")) for v in rows],
        cfg,
    )
    known = await quality_checks_repo.sources_and_changes([v.slug for v in rows])
    reviews = await forecast_checks_repo.reviews()
    out = []
    for v in rows:
        sources, changed = known[v.slug]
        ok, at = reviews.get(v.slug, (None, None))
        day = giorno_italiano(v.evento_at)
        out.append(
            fa.AcceptanceEvent(
                slug=v.slug,
                day=day,
                season=stagione(v.evento_at),
                episode=episodes[v.slug],
                comuni=v.comuni,
                outlets=outlets(sources),
                period=periodo_di(hazard, day, day, cfg),
                # Una rilettura prima dell'ultima modifica non vale più.
                reviewed_ok=ok if at is not None and at >= changed else None,
            )
        )
    return out


async def _residuals(hazard: HazardType, today: date) -> list[float] | None:
    """Lo scarto fra punteggio salvato e ricalcolato dai suoi fattori; un breakdown che non
    si rilegge vale come uno scarto pieno: è un punteggio che non si sa rifare."""
    since = datetime.combine(today - timedelta(days=1), time(), tzinfo=ROMA)
    thresholds = load_hazard_thresholds(hazard)
    # Il tetto delle frane si riconosce con la stessa precisione che si pretende qui.
    params = DiagnosisParams(reconstruction_tolerance=fa.SCORE_TOLERANCE)
    out = []
    for r in await quality_checks_repo.stored_scores(hazard, since, _SCORES, bm.protocollo().seme):
        factors = r["factors"] if isinstance(r["factors"], dict) else json.loads(r["factors"])
        d = decompose(hazard, factors, float(r["score"]), thresholds, params)
        out.append(1.0 if d is None else d.residual)
    return out or None


async def _rain(hazard: HazardType, events: list[fa.AcceptanceEvent]) -> list[dict[str, Any]]:
    """La pioggia prevista accanto a quella del radar, per evento. Si riporta, non decide."""
    if hazard is HazardType.WILDFIRE:
        return []
    folder = get_settings().radar_archive.cartella
    radar = MergingArchive(Path(folder)) if folder else None
    runs: dict[datetime, run_archive.ArchivedRun | None] = {}
    out = []
    for e in events:
        places = await comune_alerts_repo.previsione_del_giorno_prima(hazard, e.day, list(e.comuni))
        measured = disagreements.pioggia_misurata(places, e.day, radar) if radar else {}
        for p in places:
            out.append(
                {
                    "slug": e.slug,
                    "place": p.nome,
                    "forecast_mm": disagreements.pioggia_prevista(p, e.day, runs),
                    "measured_mm": measured.get(p.istat),
                }
            )
    return out


async def _replays(hazard: HazardType) -> list[dict[str, Any]]:
    return [
        {
            "id": e.id,
            "name": e.nome,
            "from": (e.metriche or {}).get("inizio"),
            "to": (e.metriche or {}).get("fine"),
        }
        for e in await esperimenti_repo.finished_by_commands([_REPLAYS[hazard]], 10)
    ]


async def _without_bulletin() -> int | None:
    runs = await esperimenti_repo.finished_by_commands(["forecast-vs-bulletin"], 1)
    found = (runs[0].metriche or {}).get("days_without_bulletin") if runs else None
    return None if found is None else int(found)


def report(
    i: fa.AcceptanceInputs,
    r: fa.AcceptanceResult,
    *,
    start: date,
    end: date,
    without_bulletin: int | None,
    rain: list[dict[str, Any]],
    replays: list[dict[str, Any]],
) -> str:
    c = r.counts
    window = (
        f"Giorni dal {start} al {end - timedelta(days=1)}."
        if start < end
        else "Nessun giorno ancora completo: gli ultimi non hanno finito la ricerca delle notizie."
    )
    lines = [
        f"# Collaudo delle previsioni: {confronto.NOMI[i.hazard].lower()}",
        "",
        f"**Verdetto: {r.outcome}** ({_OUTCOMES[r.outcome]}). {window} "
        "Il verdetto non cambia nessuna soglia, punteggio o allerta.",
        "",
        "## I punti",
        "",
        *table(
            [
                {"name": _NAMES[x.name], "outcome": _OUTCOMES[x.outcome], "reason": x.reason}
                for x in r.criteria
            ],
            {"name": "Punto", "outcome": "Esito", "reason": "Numeri"},
        ),
        "## Previsioni dal vivo",
        "",
        f"- Eventi: {c['events']}, colti {c['events_caught']}, non misurati "
        f"{c['events_not_measured']}, con la previsione scritta tardi {c['events_late']}.",
        f"- Comuni-giorno: {c['comune_days_alert']} in allerta, {c['comune_days_calm']} calmi, "
        f"{c['comune_days_late']} scritti tardi, {c['comune_days_not_measured']} non misurati.",
        "- Giorni senza bollettino nell'ultimo confronto: "
        f"{'non misurato' if without_bulletin is None else without_bulletin}.",
        "",
    ]
    if r.to_review:
        lines += [
            "## Eventi di cui rileggere le fonti",
            "",
            *(f"- `{s}`" for s in r.to_review),
            "",
        ]
    if rain:
        lines += [
            "## Pioggia prevista e misurata nei comuni degli eventi",
            "",
            *table(
                rain,
                {
                    "slug": "Evento",
                    "place": "Comune",
                    "forecast_mm": "Prevista (mm)",
                    "measured_mm": "Radar DPC (mm)",
                },
            ),
        ]
    lines += [
        "## Replay del passato",
        "",
        "Rifanno i conti su giorni già successi con il meteo d'archivio. **Non sono previsioni** "
        "e non entrano nel verdetto.",
        "",
        *(f"- corsa #{x['id']} «{x['name']}», {x['from']} → {x['to']}" for x in replays),
    ]
    return "\n".join(lines)


async def run() -> int:
    try:
        hazard = HazardType(os.getenv(HAZARD_ENV, ""))
    except ValueError:
        sys.stderr.write(f"{HAZARD_ENV}: uno fra {', '.join(h.value for h in HazardType)}\n")
        return 2
    today = comune_alerts_repo.rome_today()
    async with lifespan_pool():
        # Gli ultimi giorni no: la ricerca delle notizie non è ancora finita.
        end = today - timedelta(days=GIORNI_DI_RACCOLTA)
        start = min(await quality_checks_repo.first_full_day(hazard) or end, end)
        events = await _events(hazard, start, end)
        days, totals = await quality_checks_repo.day_states(
            hazard, start, end, {c for e in events for c in e.comuni}
        )
        second: dict[str, int] | None = None
        try:
            second = await quality_checks_repo.second_count(
                hazard, start, end, [(e.slug, e.day, e.comuni) for e in events]
            )
        except Exception as exc:
            log.warning("forecast_acceptance.second_count_failed", error=str(exc))
        inputs = fa.AcceptanceInputs(
            hazard=hazard,
            events=tuple(events),
            days=days,
            totals=totals,
            season_of={
                d: stagione(datetime.combine(d, time(12), tzinfo=ROMA))
                for k in range((end - start).days)
                for d in (start + timedelta(days=k),)
            },
            residuals=await _residuals(hazard, today),
            second_count=second,
        )
        rain = await _rain(hazard, events)
        replays = await _replays(hazard)
        without_bulletin = await _without_bulletin()
    result = fa.evaluate(inputs)
    confronto.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    md = confronto.REPORTS_DIR / f"forecast_acceptance_{hazard.value}_{today}.md"
    scrivi_report(
        md,
        report(
            inputs,
            result,
            start=start,
            end=end,
            without_bulletin=without_bulletin,
            rain=rain,
            replays=replays,
        ),
    )
    confronto.scrivi_metriche(
        md,
        {
            **fa.metrics(inputs, result),
            "from": start,
            "to": end,
            "days_without_bulletin": without_bulletin,
            "replays": replays,
        },
    )
    sys.stdout.write(f"{md}\n")
    return 0


__all__ = ["HAZARD_ENV", "outlets", "report", "run"]
