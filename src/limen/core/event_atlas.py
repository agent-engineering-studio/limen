"""L'atlante degli eventi verificati e delle allerte senza evento (#845).

Per ogni evento del registro delle verifiche: pericolo, data, luogo e fonti;
se Limen l'aveva visto prima e con quanto anticipo; per un mancato, la causa
deterministica della failure intelligence (#832). Accanto, i comuni-giorno con
un'allerta e nessun evento noto: **candidati** falsi allarmi, non falsi allarmi
provati — nel 2026 le sole fonti di verità sono la cronaca e i perimetri EFFIS.

La diagnosi è quella di ``limen failure-report``, non una seconda: le stesse
letture del repo, le stesse funzioni di :mod:`limen.core.failure_intelligence`.
Le letture sono transazioni ``readonly`` e quella delle allerte tocca
``risk_assessments`` per giorni limitati, ma costa: l'atlante sta in
``app_cache`` per :data:`CACHE_TTL_SECONDS` invece di un passo notturno
nuovo, perché il registro cambia poche volte al giorno e una cadenza in più
è proprio ciò che l'invariante dello scheduler vieta.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from limen.core.eo_quality import atlas_evidence, eo_quality_config
from limen.core.failure_intelligence import (
    CLASS_ORDER,
    Diagnosis,
    DiagnosisParams,
    diagnose_alert,
    diagnose_event,
    target_class,
)
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import HazardThresholds, load_hazard_thresholds
from limen.core.verifiche.esito import anticipo_sopra_fondo
from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import failure_intelligence_repo as repo
from limen.data.repos.failure_intelligence_repo import AlertRow, EventRow, NeighbourPeak

#: Un'ora: il registro cresce di pochi eventi al giorno, e la lettura delle
#: allerte scorre ``risk_assessments`` su un mese.
CACHE_TTL_SECONDS = 3600
DEFAULT_DAYS = 365
MAX_DAYS = 3650
#: Le allerte senza evento: un mese, come il default di ``limen failure-report``.
ALERT_DAYS = 30
#: Raggio e tolleranza dei vicini, quelli di ``limen failure-report``.
NEIGHBOUR_RADIUS_KM = 10.0
NEIGHBOUR_TOLERANCE_H = 12

#: La metà della finestra dell'ora dell'evento, per la scala ITALICA: T1
#: l'ora, T2 la mezza giornata, T3 la giornata. Un anticipo su una data
#: incerta è un intervallo, non un numero.
TIME_HALF_WIDTH_H: Mapping[str, int] = {"T1": 0, "T2": 6, "T3": 12}

OUTCOME: Mapping[str, str] = {
    "anticipata": "ahead",
    "contemporanea": "same_time",
    "mancata": "missed",
    "non_verificabile": "not_verifiable",
}

_lock = asyncio.Lock()


def neighbour_above(target: str | None, cls: str) -> bool:
    """La previsione vicina ha raggiunto la classe che serviva all'evento."""
    return target is not None and CLASS_ORDER.index(cls) >= CLASS_ORDER.index(target)


def diagnose_rows(
    events: Sequence[EventRow],
    neighbours: Mapping[str, NeighbourPeak],
    alerts: Sequence[AlertRow],
    thresholds: Mapping[HazardType, HazardThresholds],
    params: DiagnosisParams,
) -> tuple[list[Diagnosis], list[Diagnosis]]:
    """Le diagnosi degli eventi (nell'ordine di ``events``) e delle allerte."""
    out_events: list[Diagnosis] = []
    for e in events:
        extra: list[str] = []
        v = neighbours.get(e.slug)
        if v is not None and neighbour_above(target_class(e.misura.get("fondo_classe_max")), v.cls):
            extra.append("neighbour_above")
        diagnosis = diagnose_event(
            slug=e.slug,
            hazard=e.hazard,
            esito=e.esito,
            misura=e.misura,
            thresholds=thresholds[e.hazard],
            params=params,
            when=e.evento_at,
            place=e.luogo,
            precisione_ora=e.precisione_ora,
            precisione_luogo=e.precisione_luogo,
            extra_flags=extra,
            corrected=e.corrected,
        )
        out_events.append(replace(diagnosis, region=e.aoi_id))
    out_alerts = [
        replace(
            diagnose_alert(
                case=f"{a.istat}:{a.day}",
                hazard=a.hazard,
                score=a.score,
                level=a.level,
                factors=a.factors,
                factors_score=a.factors_score,
                thresholds=thresholds[a.hazard],
                params=params,
                when=a.dispatched_at,
                place=a.comune,
                cell=a.cell,
            ),
            region=a.aoi_id,
        )
        for a in alerts
    ]
    return out_events, out_alerts


def _sources(fonti: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Chi l'ha scritto, con il link e la licenza quando ci sono. Una testata è
    cronaca, un ``ente`` è un catalogo ufficiale importato (#509)."""
    out = []
    for f in fonti:
        if f.get("testata"):
            kind, label = "press", str(f["testata"])
        elif f.get("ente"):
            kind, label = "authority", str(f["ente"])
        else:
            kind, label = "other", str(f.get("titolo") or f.get("fonte") or "—")
        out.append(
            {
                "kind": kind,
                "label": label,
                "title": f.get("titolo"),
                "url": f.get("url"),
                "licence": f.get("licenza"),
            }
        )
    return out


def _lead(e: EventRow) -> dict[str, Any] | None:
    """L'anticipo sopra il fondo di un evento previsto, come intervallo quando
    l'ora dell'evento non è all'ora. ``None`` se non c'è o non si rilegge."""
    if OUTCOME.get(e.esito) != "ahead" or not e.misura.get("evento"):
        return None
    lead = anticipo_sopra_fondo(e.misura)
    if lead is None:
        return None
    hours, cls = lead
    half = TIME_HALF_WIDTH_H.get(e.precisione_ora or "T3", TIME_HALF_WIDTH_H["T3"])
    return {
        "hours": round(hours),
        "min_hours": max(round(hours - half), 0),
        "max_hours": round(hours + half),
        "class": cls,
    }


def _diagnosis(d: Diagnosis) -> dict[str, Any]:
    dec = d.evidence.decomposition if d.evidence is not None else None
    return {
        "kind": d.kind,
        "cause": d.cause.value,
        "target": d.target,
        "gap": d.gap,
        "trigger_name": dec.trigger_name if dec is not None else None,
        "trigger": dec.trigger if dec is not None else None,
        "trigger_needed": d.trigger_needed,
        "predisposition": dec.predisposition if dec is not None else None,
        "flags": list(d.flags),
    }


def event_entry(e: EventRow, d: Diagnosis) -> dict[str, Any]:
    entry = _event_entry(e, d)
    # La qualità delle evidenze satellitari (#830): solo per gli eventi con una
    # fonte satellitare, così l'atlante degli altri resta quello di prima.
    eo = atlas_evidence(e.hazard, e.fonti, eo_quality_config())
    if eo is not None:
        entry["eo_evidence"] = eo
    return entry


def _event_entry(e: EventRow, d: Diagnosis) -> dict[str, Any]:
    return {
        "id": e.slug,
        "hazard": e.hazard.value,
        "outcome": OUTCOME.get(e.esito, "not_verifiable"),
        "event_at": e.evento_at.isoformat(),
        "time_precision": e.precisione_ora,
        "place": e.luogo,
        "region": e.regione,
        "municipalities": list(e.comuni),
        "lon": e.lon,
        "lat": e.lat,
        "place_precision": e.precisione_luogo,
        "sources": _sources(e.fonti),
        "background": d.background,
        "forecast_max": d.forecast_max,
        "lead": _lead(e),
        "diagnosis": _diagnosis(d),
    }


def alert_entry(a: AlertRow, d: Diagnosis) -> dict[str, Any]:
    return {
        "id": f"{a.hazard.value}:{a.istat}:{a.day.isoformat()}",
        "hazard": a.hazard.value,
        "istat": a.istat,
        "municipality": a.comune,
        "day": a.day.isoformat(),
        "dispatched_at": a.dispatched_at.isoformat(),
        "level": a.level,
        "score": a.score,
        "lon": a.lon,
        "lat": a.lat,
        "diagnosis": _diagnosis(d),
    }


def _counts(
    events: Sequence[dict[str, Any]], alerts: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Per pericolo, gli eventi per esito sul totale del registro nella
    finestra, e le allerte candidate: il denominatore è sempre accanto."""
    by = Counter((e["hazard"], e["outcome"]) for e in events)
    n_alerts = Counter(a["hazard"] for a in alerts)
    return [
        {
            "hazard": h.value,
            "events": sum(by[(h.value, o)] for o in OUTCOME.values()),
            "ahead": by[(h.value, "ahead")],
            "same_time": by[(h.value, "same_time")],
            "missed": by[(h.value, "missed")],
            "not_verifiable": by[(h.value, "not_verifiable")],
            "alerts_without_event": n_alerts[h.value],
        }
        for h in HazardType
    ]


def build_atlas(
    events: Sequence[EventRow],
    alerts: Sequence[AlertRow],
    event_diagnoses: Sequence[Diagnosis],
    alert_diagnoses: Sequence[Diagnosis],
    *,
    generated_at: datetime,
    events_from: datetime,
    alerts_from: datetime,
) -> dict[str, Any]:
    ev = [event_entry(e, d) for e, d in zip(events, event_diagnoses, strict=True)]
    al = [alert_entry(a, d) for a, d in zip(alerts, alert_diagnoses, strict=True)]
    ev.sort(key=lambda x: x["event_at"], reverse=True)
    al.sort(key=lambda x: x["dispatched_at"], reverse=True)
    return {
        "generated_at": generated_at.isoformat(),
        "events_from": events_from.isoformat(),
        "alerts_from": alerts_from.isoformat(),
        "alerts_to": generated_at.isoformat(),
        "counts": _counts(ev, al),
        "events": ev,
        "alerts_without_event": al,
    }


async def load_atlas(
    *, days: int, neighbour_days: int, now: datetime | None = None
) -> dict[str, Any]:
    """Legge e diagnostica. I vicini si cercano solo per i mancati ancora
    dentro la retention di ``risk_assessments`` (``neighbour_days``, 0 =
    nessuna): più indietro la query non troverebbe niente, e costerebbe."""
    now = now or datetime.now(UTC)
    events_from = now - timedelta(days=days)
    alerts_from = now - timedelta(days=min(days, ALERT_DAYS))
    events = await repo.verified_events(dal=events_from, al=None)
    vicini_dal = now - timedelta(days=neighbour_days) if neighbour_days > 0 else events_from
    missed = [e.slug for e in events if e.esito == "mancata" and e.evento_at >= vicini_dal]
    neighbours = await repo.neighbour_peaks(
        missed, radius_km=NEIGHBOUR_RADIUS_KM, tolerance_h=NEIGHBOUR_TOLERANCE_H
    )
    alerts = await repo.alerts_without_event(dal=alerts_from, al=now)
    thresholds = {h: load_hazard_thresholds(h) for h in HazardType}
    ev_d, al_d = diagnose_rows(events, neighbours, alerts, thresholds, DiagnosisParams())
    return build_atlas(
        events,
        alerts,
        ev_d,
        al_d,
        generated_at=now,
        events_from=events_from,
        alerts_from=alerts_from,
    )


def cache_key(days: int) -> str:
    return f"events_atlas:v1:{days}"


async def cached_atlas(
    cache: DistributedCache, *, days: int, neighbour_days: int
) -> dict[str, Any]:
    """L'atlante da ``app_cache``, o rifatto e salvato. Il lock del processo
    evita che più visite a cache scaduta rifacciano le letture insieme."""
    key = cache_key(days)
    hit = await cache.get_json(key)
    if isinstance(hit, dict):
        return hit
    async with _lock:
        hit = await cache.get_json(key)
        if isinstance(hit, dict):
            return hit
        atlas: dict[str, Any] = json.loads(
            json.dumps(await load_atlas(days=days, neighbour_days=neighbour_days), default=str)
        )
        await cache.set_json(key, atlas, ttl_seconds=CACHE_TTL_SECONDS)
        return atlas


__all__ = [
    "ALERT_DAYS",
    "CACHE_TTL_SECONDS",
    "DEFAULT_DAYS",
    "MAX_DAYS",
    "OUTCOME",
    "alert_entry",
    "build_atlas",
    "cache_key",
    "cached_atlas",
    "diagnose_rows",
    "event_entry",
    "load_atlas",
    "neighbour_above",
]
