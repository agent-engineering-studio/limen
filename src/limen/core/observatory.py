"""L'Osservatorio scientifico (#834): il tabellone delle misure, in sola lettura.

Non misura niente di nuovo: rimette in fila, pericolo per pericolo, i numeri che
esistono già e ne dice la fonte, il denominatore e il periodo.

- **verifiche dal vivo**: il registro ``verifiche_eventi`` letto con la stessa
  ``riepiloga`` di ``limen verifications-report``, quindi gli stessi numeri del
  report. Il carico di quel report scandisce tutto lo storico previsionale
  (oltre 150 s): qui non si calcola, e lo si dice;
- **benchmark** (#826): l'ultimo finito del pericolo, con gli intervalli
  bootstrap che il benchmark porta e il gate di ogni sfidante;
- **backtest**: l'ultimo finito del pericolo, dal suo ``.metriche.json``.

Il tasso di base sta sempre accanto al hit rate, con la sua definizione: per le
verifiche è il comune già ≥ Moderato nei giorni di fondo; per il benchmark e il
backtest frane è il carico, cioè quanti eventi coglierebbe un'allerta a caso
con lo stesso carico. Un valore assente è ``None``, mai zero; un intervallo che
la fonte non dà è ``None``, e la pagina lo scrive.

Il gate di uno sfidante non è una promozione: la promozione è dell'operatore
(``limen.ml.promozione``, ``mlflow models transition-stage``).
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.caching.postgres_cache import DistributedCache
from limen.data.repos import esperimenti_repo
from limen.data.repos.esperimenti_repo import Esperimento
from limen.data.repos.verifiche_eventi_repo import RigaVerifica, elenca_corrette

if TYPE_CHECKING:
    from limen.cli.verifiche_report import Riepilogo

log = get_logger(__name__)

CACHE_TTL_SECONDS = 600
CACHE_KEY = "observatory:v1"
#: Quanti esperimenti entrano nel registro della pagina.
REGISTER_LIMIT = 100

_BACKTEST_HAZARD = {
    "backtest": HazardType.LANDSLIDE,
    "backtest-flood": HazardType.FLOOD,
    "backtest-wildfire": HazardType.WILDFIRE,
}

_lock = asyncio.Lock()


def _num(x: Any) -> float | None:
    if isinstance(x, bool) or not isinstance(x, int | float):
        return None
    return float(x) if math.isfinite(float(x)) else None


def _int(x: Any) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) else None


def _ratio(num: int | None, den: int | None) -> dict[str, Any]:
    """Una quota con il suo numeratore e denominatore; ``None`` senza denominatore."""
    value = num / den if num is not None and den else None
    return {"value": value, "numerator": num, "denominator": den}


def _share(value: Any, den: int | None = None) -> dict[str, Any]:
    """Una quota letta da un report: il numeratore non c'è, il denominatore se c'è."""
    return {"value": _num(value), "numerator": None, "denominator": den}


def _lift(hit: float | None, base: float | None) -> float | None:
    return hit / base if hit is not None and base else None


def _iso(d: datetime | None) -> str | None:
    return d.isoformat() if d else None


def _interval(i: Any) -> dict[str, float | None] | None:
    """Un intervallo bootstrap del benchmark, o ``None`` se la fonte non lo dà."""
    if not isinstance(i, Mapping):
        return None
    low, high = _num(i.get("basso")), _num(i.get("alto"))
    if low is None or high is None:
        return None
    return {"estimate": _num(i.get("stima")), "low": low, "high": high}


# --- verifiche dal vivo -------------------------------------------------------


def live(s: Riepilogo, righe: Sequence[RigaVerifica]) -> dict[str, Any]:
    """Le verifiche di un pericolo, con gli stessi conti del report."""
    date = [r.evento_at for r in righe if r.hazard is s.hazard]
    hit = _ratio(s.apparenti, s.verificati)
    base = _ratio(s.fondo_moderato, s.verificati)
    return {
        "source": "verifiche",
        "unit": "event",
        "period": {
            "from": _iso(min(date)) if date else None,
            "to": _iso(max(date)) if date else None,
        },
        "events": s.verificati,
        "unverifiable": s.non_verificabili,
        "hit_rate": hit,
        "base_rate": {**base, "definition": "background_moderate"},
        "lift": _lift(hit["value"], base["value"]),
        "anticipated": _ratio(s.anticipate, s.verificati),
        "missed": s.mancate,
        "far": None,
        "alert_load": None,
        "lead_time": {
            "kind": "median_hours",
            "value": s.anticipo_mediano_ore,
            "n": s.anticipate,
        },
        "interval": None,
    }


# --- benchmark ----------------------------------------------------------------


def _reading(m: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Una lettura (a carico fisso o alle soglie pubbliche) di un motore."""
    if not isinstance(m, Mapping):
        return None
    verificabili = _int(m.get("verificabili"))
    comuni_giorno = _int(m.get("comuni_giorno"))
    load = _num(m.get("carico"))
    recall = _ratio(_int(m.get("colti")), verificabili)
    if recall["value"] is None:
        recall["value"] = _num(m.get("recall"))
    lead = m.get("colti_con_anticipo")
    return {
        "threshold": _num(m.get("soglia")),
        "events": _int(m.get("eventi")),
        "hit_rate": recall,
        "hit_rate_lead": _ratio(
            _int(m.get("colti_certi")), _int(m.get("verificabili_con_anticipo"))
        ),
        "base_rate": {**_share(load, comuni_giorno), "definition": "alert_load"},
        "lift": _lift(recall["value"], load),
        "alert_load": _share(load, comuni_giorno),
        "far": _share(m.get("far")),
        "precision": _num(m.get("precisione")),
        "pr_auc": _num(m.get("pr_auc")),
        "lead_time": {
            "kind": "caught_by_days",
            "denominator": verificabili,
            "days": {
                str(k): _int(v) for k, v in (lead.items() if isinstance(lead, Mapping) else ())
            },
        },
    }


def _period(v: Any) -> dict[str, Any] | None:
    """``[primo, ultimo, giorni]`` del benchmark, scritto dal 2026-12 in poi."""
    if isinstance(v, Sequence) and not isinstance(v, str) and len(v) == 3:
        return {"from": str(v[0]), "to": str(v[1]), "days": _int(v[2])}
    return None


def benchmark(e: Esperimento) -> dict[str, Any] | None:
    """L'ultimo benchmark di un pericolo: champion e sfidanti, con gli intervalli."""
    m = e.metriche
    if not isinstance(m, Mapping) or not isinstance(m.get("motori"), Mapping):
        return None
    motori: Mapping[str, Any] = m["motori"]
    gate = m.get("gate") if isinstance(m.get("gate"), Mapping) else {}
    confronti = m.get("confronti") if isinstance(m.get("confronti"), Mapping) else {}
    nomi = list(motori)
    champion = (benchmark_engines(m) or ({}, None))[1]
    engines = []
    for nome in nomi:
        lt = motori[nome] if isinstance(motori[nome], Mapping) else {}
        g = (gate or {}).get(nome)
        c = (confronti or {}).get(nome)
        engines.append(
            {
                "engine": nome,
                "role": "champion" if nome == champion else "challenger",
                "at_fixed_load": _reading(lt.get("a_carico")),
                "at_public_thresholds": _reading(lt.get("pubblica")),
                "interval_hit_rate": _interval(lt.get("recall_a_carico")),
                "interval_hit_rate_lead": _interval(lt.get("recall_certa_a_carico")),
                "interval_public_hit_rate": _interval(lt.get("recall_pubblica")),
                "gate": None
                if not isinstance(g, Mapping)
                else {"outcome": g.get("outcome"), "reasons": list(g.get("reasons") or [])},
                "difference": None
                if not isinstance(c, Mapping)
                else _interval(c.get("differenza")),
                "non_regression": None if not isinstance(c, Mapping) else c.get("non_regredisce"),
            }
        )
    return {
        "source": "benchmark",
        "unit": "comune_day",
        "experiment_id": e.id,
        "name": e.nome,
        "finished_at": _iso(e.finito_at),
        "test_period": _period(m.get("giorni_prova")),
        "calibration_period": _period(m.get("giorni_calibrazione")),
        "manifest": m.get("manifest"),
        "champion": champion,
        "engines": engines,
        "decision": e.decisione,
        "decision_note": e.decisione_nota,
    }


# --- backtest -----------------------------------------------------------------


def _cell_block(comando: str, m: Mapping[str, Any]) -> Mapping[str, Any] | None:
    if comando == "backtest-flood":
        modi = m.get("per_modalita")
        if not isinstance(modi, Mapping):
            return None
        return next(
            (v for v in modi.values() if isinstance(v, Mapping) and v.get("misurabile")), None
        )
    blocco = m.get("per_cella")
    return blocco if isinstance(blocco, Mapping) else None


def backtest(e: Esperimento) -> dict[str, Any] | None:
    """L'ultimo backtest finito di un pericolo, dal suo ``.metriche.json``."""
    m = e.metriche
    if not isinstance(m, Mapping):
        return None
    c = _cell_block(e.comando, m)
    if c is None:
        return None
    hit = _num(c.get("hit_rate"))
    events = next(
        (n for k in ("eventi", "incendi", "celle_vere") if (n := _int(c.get(k))) is not None),
        None,
    )
    if e.comando == "backtest":
        load = _num(c.get("quota_celle_in_allerta"))
        base = {**_share(load), "definition": "alert_load"}
        alert_load: dict[str, Any] | None = _share(load)
    else:
        base = {**_share(c.get("base_rate")), "definition": "season_base_rate"}
        carico = c.get("carico_celle")
        alert_load = _share(carico) if _num(carico) is not None else None
    return {
        "source": "backtest",
        "unit": "cell",
        "experiment_id": e.id,
        "name": e.nome,
        "command": e.comando,
        "aoi": m.get("aoi"),
        "finished_at": _iso(e.finito_at),
        "period": {"from": m.get("inizio"), "to": m.get("fine")},
        "events": events,
        "hit_rate": {"value": hit, "numerator": _int(c.get("colti")), "denominator": events},
        "base_rate": base,
        "lift": _lift(hit, base["value"]),
        "far": _share(c.get("far")),
        "alert_load": alert_load,
        "lead_time": {"kind": "mean_hours", "value": _num(c.get("anticipo_medio_ore"))},
        "interval": None,
        "decision": e.decisione,
        "decision_note": e.decisione_nota,
    }


# --- registro -----------------------------------------------------------------


def headline(comando: str, metriche: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """La metrica principale di una corsa finita, o ``None`` se il comando non ne ha una."""
    if not isinstance(metriche, Mapping):
        return None
    if comando == "benchmark":
        b = benchmark_metric(metriche)
        return None if b is None else {"key": "hit_rate_lead_at_fixed_load", "value": b}
    if comando in _BACKTEST_HAZARD:
        c = _cell_block(comando, metriche)
        v = None if c is None else _num(c.get("hit_rate"))
        return None if v is None else {"key": "hit_rate", "value": v}
    return None


def benchmark_metric(m: Mapping[str, Any]) -> float | None:
    """La recall con anticipo dimostrato del champion, a carico fisso: l'obiettivo di #345."""
    b = benchmark_engines(m)
    if b is None:
        return None
    motori, champion = b
    lt = motori.get(champion) if champion else None
    r = lt.get("recall_certa_a_carico") if isinstance(lt, Mapping) else None
    return _num(r.get("stima")) if isinstance(r, Mapping) else None


def benchmark_engines(m: Mapping[str, Any]) -> tuple[Mapping[str, Any], str | None] | None:
    """I motori di un benchmark e il nome del champion: quello del manifest, o
    l'unico senza gate (il gate c'è solo per gli sfidanti)."""
    motori = m.get("motori")
    if not isinstance(motori, Mapping):
        return None
    gate = m.get("gate") if isinstance(m.get("gate"), Mapping) else {}
    champion = m.get("champion") if m.get("champion") in motori else None
    return motori, champion or next((n for n in motori if n not in (gate or {})), None)


def register_entry(e: Esperimento) -> dict[str, Any]:
    finished = e.stato == "finito"
    return {
        "id": e.id,
        "name": e.nome,
        "hazard": e.hazard_type,
        "command": e.comando,
        "issue": e.issue,
        "status": e.stato,
        "finished_at": _iso(e.finito_at),
        "metric": headline(e.comando, e.metriche) if finished else None,
        "decision": e.decisione,
        "decision_note": e.decisione_nota,
        "decision_at": _iso(e.decisione_at),
        "commit": (e.provenienza or {}).get("commit"),
        "report_url": f"/api/lab/esperimenti/{e.id}/report" if finished else None,
    }


def _hazard_of(e: Esperimento) -> str | None:
    if e.comando in _BACKTEST_HAZARD and e.hazard_type is None:
        return _BACKTEST_HAZARD[e.comando].value
    return e.hazard_type


def _latest(
    esperimenti: Iterable[Esperimento], hazard: str, comandi: set[str]
) -> Esperimento | None:
    finiti = [
        e
        for e in esperimenti
        if e.stato == "finito" and e.comando in comandi and _hazard_of(e) == hazard and e.metriche
    ]
    return max(finiti, key=lambda e: (e.finito_at or e.creato_at, e.id), default=None)


def build(
    righe: Sequence[RigaVerifica],
    esperimenti: Sequence[Esperimento],
    *,
    engine: str,
    mode: str,
    now: datetime,
    degraded: Sequence[str] = (),
) -> dict[str, Any]:
    """Pure: il tabellone, dai dati che esistono già.

    ``degraded`` nomina le letture fallite: la loro parte è vuota perché non
    letta, non perché non ci sia niente."""
    # Import differito: `cli.verifiche_report` porta `anticipo_repo`, che a sua
    # volta importa `limen.api` — da qui, al caricamento dell'endpoint, un ciclo.
    from limen.cli.verifiche_report import riepiloga

    riepiloghi = {s.hazard: s for s in riepiloga(list(righe))}
    hazards = []
    for h in HazardType:
        b = _latest(esperimenti, h.value, {"benchmark"})
        t = _latest(esperimenti, h.value, set(_BACKTEST_HAZARD))
        s = riepiloghi.get(h)
        hazards.append(
            {
                "hazard": h.value,
                "live": live(s, righe) if s else None,
                "benchmark": benchmark(b) if b else None,
                "backtest": backtest(t) if t else None,
            }
        )
    return {
        "generated_at": now.isoformat(),
        "degraded": list(degraded),
        "champion": {"engine": engine, "mode": mode, "promotion": "operator"},
        "hazards": hazards,
        "experiments": [register_entry(e) for e in esperimenti[:REGISTER_LIMIT]],
    }


async def load(*, engine: str, mode: str, now: datetime | None = None) -> dict[str, Any]:
    """Le letture; una che fallisce lascia vuota la sua parte, non la pagina."""
    degraded: list[str] = []
    righe: list[RigaVerifica] = []
    esperimenti: list[Esperimento] = []
    try:
        righe = await elenca_corrette()
    except Exception as exc:
        log.warning("integration.degraded", label="observatory.verifiche", error=str(exc))
        degraded.append("verifiche")
    try:
        esperimenti = await esperimenti_repo.lista(500, 0)
    except Exception as exc:
        log.warning("integration.degraded", label="observatory.experiments", error=str(exc))
        degraded.append("experiments")
    return build(
        righe,
        esperimenti,
        engine=engine,
        mode=mode,
        now=now or datetime.now(UTC),
        degraded=degraded,
    )


async def cached(cache: DistributedCache, *, engine: str, mode: str) -> dict[str, Any]:
    """Il tabellone da ``app_cache``, o rifatto e salvato. Una lettura degradata
    non si salva: la visita dopo riprova."""
    hit = await cache.get_json(CACHE_KEY)
    if isinstance(hit, dict):
        return hit
    async with _lock:
        hit = await cache.get_json(CACHE_KEY)
        if isinstance(hit, dict):
            return hit
        report: dict[str, Any] = json.loads(json.dumps(await load(engine=engine, mode=mode)))
        if not report["degraded"]:
            await cache.set_json(CACHE_KEY, report, ttl_seconds=CACHE_TTL_SECONDS)
        return report


__all__ = [
    "CACHE_KEY",
    "CACHE_TTL_SECONDS",
    "backtest",
    "benchmark",
    "build",
    "cached",
    "headline",
    "live",
    "load",
    "register_entry",
]
