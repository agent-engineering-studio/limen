"""I conteggi che i controlli sulle previsioni aspettano (#1048), in sola lettura.

Ogni conteggio si legge da solo: se una lettura fallisce quel valore è ``None``
(«non letto») e gli altri restano.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.core import forecast_checks as fc
from limen.core.catalogo_verita import configurazione
from limen.core.confronto_bollettino import giorno_italiano
from limen.core.lab import Corsa, next_due, periodic_name
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.quality_checks import ALERT_WINDOW_DAYS
from limen.core.rapporto_bollettino import GIORNI_DI_RACCOLTA, assegna_episodi
from limen.data.db import acquire
from limen.data.repos import (
    comune_alerts_repo,
    dataset_versions_repo,
    esperimenti_repo,
    quality_checks_repo,
)
from limen.data.repos.verifiche_eventi_repo import elenca_corrette

log = get_logger(__name__)

FACT_CHECK = ("fact_check", "daily")
EVENT_REVIEW = "event_review"

#: I giorni finiti in cui ogni comune ha un valore misurato, per ogni pericolo:
#: all'orizzonte 0, e anche nella previsione del giorno prima.
_COMPLETE_DAYS_SQL = """
WITH per_day AS (
    SELECT day, hazard_type,
           count(*) FILTER (WHERE horizon_h = 0 AND (alert OR (NOT alert AND measured_now)))
               AS observed,
           count(*) FILTER (WHERE horizon_h = 24 AND alert IS NOT NULL) AS forecast
    FROM comune_alerts
    WHERE horizon_h IN (0, 24) AND day < $1 AND day >= $3
    GROUP BY day, hazard_type
), whole AS (SELECT max(observed) AS n FROM per_day)
SELECT count(*) FILTER (WHERE measured) AS measured,
       count(*) FILTER (WHERE measured AND forecast) AS both_sides
FROM (
    SELECT day, count(*) = $2 AND bool_and(observed = whole.n) AS measured,
           bool_and(per_day.forecast = whole.n) AS forecast
    FROM per_day, whole
    WHERE whole.n > 0
    GROUP BY day
) d
"""


async def _days(today: date) -> dict[str, int | None]:
    async with acquire() as conn:
        r = await conn.fetchrow(
            _COMPLETE_DAYS_SQL, today, len(HazardType), today - timedelta(days=ALERT_WINDOW_DAYS)
        )
    return {"measured_days": int(r["measured"]), "consistency_days": int(r["both_sides"])}


async def _comparable(today: date) -> dict[str, int | None]:
    """I giorni con una previsione misurata e la ricerca delle notizie finita. Un giorno in cui
    la previsione non è girata non conta. Gli incendi non hanno un bollettino."""
    async with acquire() as conn:
        n = await conn.fetchval(
            "SELECT count(DISTINCT day) FROM comune_alerts WHERE horizon_h = 24 "
            "AND hazard_type IN ('landslide', 'flood') AND alert IS NOT NULL "
            "AND day >= $1 AND day < $2",
            today - timedelta(days=ALERT_WINDOW_DAYS),
            today - timedelta(days=GIORNI_DI_RACCOLTA),
        )
    return {"comparable_days": int(n)}


async def _events(today: date) -> dict[str, int | None]:
    async with acquire() as conn:
        regions = {
            str(r["istat_code"]): str(r["aoi_id"])
            for r in await conn.fetch("SELECT istat_code, aoi_id FROM comuni")
        }
    # Gli stessi eventi che il collaudo potrà contare: né prima delle previsioni, né oggi.
    end = today - timedelta(days=GIORNI_DI_RACCOLTA)
    first = {h: await quality_checks_repo.first_full_day(h) for h in HazardType}
    rows = [
        v
        for v in await elenca_corrette()
        if v.comuni and (start := first[v.hazard]) and start <= giorno_italiano(v.evento_at) < end
    ]
    episodes = assegna_episodi(
        [(v.slug, v.hazard, v.evento_at, v.comuni[0], regions.get(v.comuni[0], "")) for v in rows],
        configurazione(),
    )
    out: dict[str, int | None] = {}
    for h in HazardType:
        mine = [v for v in rows if v.hazard is h]
        out[f"events_{h.value}"] = len(mine)
        out[f"episodes_{h.value}"] = len({episodes[v.slug] for v in mine})
    # La domanda sulle classi vale per il pericolo che ha più casi.
    best = max(HazardType, key=lambda h: (out[f"events_{h.value}"], out[f"episodes_{h.value}"]))
    out["events_any"] = out[f"events_{best.value}"]
    out["episodes_any"] = out[f"episodes_{best.value}"]
    return out


async def fact_check_days(today: date) -> dict[date, bool]:
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT version, metadata FROM dataset_versions "
            "WHERE source = $1 AND dataset = $2 AND version >= $3",
            *FACT_CHECK,
            (today - timedelta(days=60)).isoformat(),
        )
    return {
        date.fromisoformat(r["version"]): bool(json.loads(r["metadata"]).get("unattended"))
        for r in rows
    }


async def _streak(today: date) -> dict[str, int | None]:
    return {"fact_check_streak": fc.streak(await fact_check_days(today), today)}


async def _runs(_: date) -> dict[str, int | None]:
    """Dalle metriche delle ultime corse: nessuna corsa ancora vale zero, non «non letto»."""

    async def last(command: str, **parameters: str) -> dict[str, Any]:
        for e in await esperimenti_repo.finished_by_commands([command], 200):
            if e.metriche and all(e.parametri.get(k) == v for k, v in parameters.items()):
                return e.metriche
        return {}

    canary = [
        e.metriche
        for e in await esperimenti_repo.finished_by_commands(["glofas-canary"], 200)
        if e.metriche
        and e.parametri.get("LIMEN_GLOFAS_CANARY_DATASET") == "reforecast"
        and e.parametri.get("LIMEN_GLOFAS_CANARY_FORM") == "v5"
    ]
    # Un ciclo pubblicato non sparisce: un catalogo che oggi non risponde non lo cancella.
    if any(m.get("reference_cycle") for m in canary):
        cycle: int | None = 1
    else:
        cycle = None if canary and canary[0].get("catalogue_read") is False else 0
    consistency = await last("quality-check", LIMEN_QUALITY_CHECK_NAME="forecast_consistency")
    return {
        "limen_errors": int((await last("forecast-vs-bulletin")).get("limen_errors", 0)),
        "explained_errors": int((await last("disagreements")).get("explained_errors", 0)),
        "glofas_v5_cycle": cycle,
        # `None` scritto dalla corsa: manca l'archivio del radar o delle previsioni.
        "rain_days": consistency.get("rain_days", 0),
    }


_READERS: tuple[tuple[Callable[[date], Awaitable[dict[str, int | None]]], str], ...] = (
    (_days, "days"),
    (_comparable, "comparable"),
    (_events, "events"),
    (_streak, "fact_check"),
    (_runs, "runs"),
)


async def read_facts(today: date | None = None) -> dict[str, int | None]:
    day = today or comune_alerts_repo.rome_today()
    facts: dict[str, int | None] = dict.fromkeys(fc.FACTS)
    facts["always"] = 1
    for reader, label in _READERS:
        try:
            facts.update(await reader(day))
        except Exception as exc:
            log.warning("integration.degraded", label=f"forecast_checks.{label}", error=str(exc))
    return facts


async def statuses(today: date | None = None) -> dict[str, Any]:
    """Lo stato di ogni controllo: la stessa lettura per comando, MCP e pagina."""
    checks = fc.register().checks
    facts = await read_facts(today)
    runs: dict[str, dict[str, Any]] = {}
    finished: dict[str, dict[str, Any]] = {}
    names = [c.run_name for c in checks if c.run]
    runs_read = True
    try:
        runs = await esperimenti_repo.latest_by_names(names)
        finished = await esperimenti_repo.latest_by_names(names, solo_finite=True)
    except Exception as exc:
        log.warning("integration.degraded", label="forecast_checks.latest_runs", error=str(exc))
        runs_read = False
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "checks": [
            {**status.as_dict(), "next_due": _next_due(status, runs.get(c.run_name))}
            for c in checks
            # Un controllo ritirato esce dall'elenco: non è né superato né fallito.
            if c.closed is None or c.closed.state != "withdrawn"
            for status in (
                fc.evaluate(
                    c,
                    facts,
                    runs.get(c.run_name),
                    finished.get(c.run_name),
                    runs_read=runs_read,
                ),
            )
        ],
    }


def _next_due(s: fc.CheckStatus, newest: dict[str, Any] | None) -> str | None:
    """Quando torna in coda; ``None`` se aspetta ancora i dati, è chiuso o non ha una corsa."""
    c = s.check
    if c.run is None or c.closed is not None or s.state in ("waiting", "unknown"):
        return None
    due = next_due(
        Corsa(nome=c.run_name, comando=c.run.command, parametri=c.run.parameters, every=c.every),
        None if newest is None else str(newest["nome"]),
        datetime.now(UTC),
    )
    return None if due is None else due.isoformat()


async def due_runs(today: date) -> list[esperimenti_repo.Nuova]:
    """Le corse dei controlli maturi, una per periodo, da mettere in coda."""
    return [
        esperimenti_repo.Nuova(
            nome=periodic_name(c.run_name, c.every, today),
            periodica=True,
            hazard=c.hazard,
            comando=c.run.command,
            parametri=c.run.parameters,
            argomenti=[],
            issue=c.issue,
            descrizione=c.waits_for.it,
            priorita=30,
            dipende_da=[],
        )
        for c in fc.due(await read_facts(today))
        if c.run is not None and c.every is not None
    ]


async def record_fact_check(day: date, *, unattended: bool, events: int, searches: int) -> bool:
    """Segna finita la verifica di ``day``; ritorna se il giorno resta senza interventi."""
    known = (await fact_check_days(day)).get(day, True)
    alone = unattended and known
    await dataset_versions_repo.record(
        source=FACT_CHECK[0],
        dataset=FACT_CHECK[1],
        version=day.isoformat(),
        metadata={"unattended": alone, "events": events, "searches": searches},
    )
    return alone


async def record_review(slug: str, day: date, *, ok: bool, note: str) -> None:
    # L'orologio del database, lo stesso delle correzioni con cui si confronta.
    async with acquire() as conn:
        now: datetime = await conn.fetchval("SELECT clock_timestamp()")
    await dataset_versions_repo.record(
        source=EVENT_REVIEW,
        dataset=slug,
        version=day.isoformat(),
        # `fetched_at` resta quello della prima riga del giorno: l'ora vera va qui.
        metadata={"ok": ok, "note": note, "reviewed_at": now.isoformat()},
    )


async def reviews() -> dict[str, tuple[bool, datetime]]:
    """L'ultima rilettura delle fonti di ogni evento: l'esito e quando."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT DISTINCT ON (dataset) dataset, metadata FROM dataset_versions "
            "WHERE source = $1 ORDER BY dataset, version DESC, id DESC",
            EVENT_REVIEW,
        )
    return {
        str(r["dataset"]): (bool(m["ok"]), datetime.fromisoformat(m["reviewed_at"]))
        for r in rows
        for m in (json.loads(r["metadata"]),)
    }


__all__ = [
    "due_runs",
    "fact_check_days",
    "read_facts",
    "record_fact_check",
    "record_review",
    "reviews",
    "statuses",
]
