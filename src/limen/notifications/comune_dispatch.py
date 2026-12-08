"""La spedizione dell'allerta pubblica per comune (#884), fuori dal workflow per regione.

Gira nel job orario **dopo** ``compute_and_store_safe(hazard, oggi, 0)``: un
comune che supera la soglia in questo sweep parte in questo sweep, non in
quello dopo. Con ``ALERT__LEVEL=cell`` non si chiama.

* Si spediscono solo i comuni con ``alert`` vero. «Non misurato» (``None``, o
  nessuna riga) non parte mai e non conta come calmo.
* Dedup per (comune, pericolo, giorno italiano): un comune-giorno in allerta
  parte una volta, e una seconda solo se il valore sale oltre quello già
  spedito (``alert_dispatches.score``).
* Governo del volume come per le celle: sopra il tetto orario del canale più
  carico il giro va in coda (``alert_aggregates`` ``queued``, nessuna riga in
  ``alert_dispatches``); altrimenti esce e si scrive ``sent``.
* Testo deterministico, nessun LLM.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from limen.config.settings import Settings
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos import comune_alerts_repo
from limen.data.repos.alert_aggregates_repo import (
    comuni_queued,
    insert_aggregates,
    record_sends,
    sends_last_hour,
)
from limen.data.repos.alert_dispatches_repo import (
    AlertDispatchRow,
    comune_day_max_sent,
    insert_many,
)
from limen.notifications.comune_payload import build_comune_payload, level_of
from limen.notifications.governance import ComuneAggregate, rate_limit_verdict

if TYPE_CHECKING:
    from limen.notifications.dispatcher import NotificationDispatcher

log = get_logger(__name__)

_LEVEL_FROM_STRING = {lvl.value: lvl for lvl in RiskLevel}
_RANK = [RiskLevel.None_, RiskLevel.Low, RiskLevel.Moderate, RiskLevel.High, RiskLevel.VeryHigh]


def _aggregate(r: comune_alerts_repo.ComuneAlertRow, hazard: HazardType) -> ComuneAggregate:
    assert r.value is not None
    return ComuneAggregate(
        istat_code=r.istat_code,
        comune=r.name,
        aoi_id=r.aoi_id,
        hazard=hazard,
        max_level=level_of(r.value, hazard),
        max_score=min(max(r.value, 0.0), 1.0),
        cells_count=0,
        top_cells=(),
    )


async def _enqueue_subscribers(
    rows: list[comune_alerts_repo.ComuneAlertRow],
    hazard: HazardType,
    aoi_id: str,
    settings: Settings,
) -> None:
    from limen.notifications import telegram_subscribers

    if not telegram_subscribers.active(settings.notifications.telegram):
        return
    try:
        alerts = []
        for r in rows:
            assert r.value is not None
            lv = level_of(r.value, hazard).value
            alerts.append(telegram_subscribers.ComuneAlert(r.istat_code, r.name, lv, {lv: 1}))
        await telegram_subscribers.enqueue_comuni(
            alerts,
            hazard=hazard,
            aoi_id=aoi_id,
            map_base_url=settings.alert.map_base_url,
            window=timedelta(minutes=settings.alert.dedup_window_minutes),
        )
    except Exception as exc:
        log.warning(
            "alert_dispatch.subscribers.degraded",
            aoi_id=aoi_id,
            error=str(exc)[:300],
            error_type=type(exc).__name__,
        )


async def dispatch_comune_alerts(
    dispatcher: NotificationDispatcher | None,
    settings: Settings,
    hazard: HazardType,
    *,
    now: datetime | None = None,
) -> int:
    """Spedisce i comuni in allerta oggi per il pericolo. Torna quanti sono usciti."""
    now = now or datetime.now(UTC)
    _, rows = await comune_alerts_repo.fetch_alerts(hazard, 0, now=now, only_alerting=True)
    # «Non misurato» non parte mai, qualunque sia il filtro a monte.
    rows = [r for r in rows if r.alert is True and r.value is not None]
    if not rows:
        return 0
    today = comune_alerts_repo.rome_today(now)
    gov = settings.notifications.rate_limit
    bypass = _LEVEL_FROM_STRING.get(gov.bypass_level, RiskLevel.High)
    by_aoi: dict[str, list[comune_alerts_repo.ComuneAlertRow]] = defaultdict(list)
    for r in rows:
        by_aoi[r.aoi_id].append(r)

    sent_total = 0
    for aoi_id, aoi_rows in sorted(by_aoi.items()):
        await _enqueue_subscribers(aoi_rows, hazard, aoi_id, settings)
        already = await comune_day_max_sent(
            [r.istat_code for r in aoi_rows], day=today, hazard=hazard
        )
        fresh = [
            r
            for r in aoi_rows
            if r.value is not None and r.value > already.get(r.istat_code, float("-inf"))
        ]
        if not fresh:
            log.info("alert_dispatch.comune.dedup_all", aoi_id=aoi_id, hazard=hazard.value)
            continue
        aggregates = [_aggregate(r, hazard) for r in fresh]
        worst = max((a.max_level for a in aggregates), key=_RANK.index)
        channels = dispatcher.channel_names if dispatcher is not None else []
        load = max([await sends_last_hour(c, now=now) for c in channels], default=0)
        verdict = rate_limit_verdict(
            sends_last_hour=load,
            max_per_hour=gov.max_per_hour,
            level=worst,
            bypass_level=bypass,
            enabled=gov.enabled,
        )
        if verdict == "queue":
            queued = await comuni_queued(
                {a.istat_code for a in aggregates if a.istat_code}, hazard=hazard
            )
            new = [a for a in aggregates if a.istat_code not in queued]
            await insert_aggregates(new, state="queued")
            log.info(
                "alert_dispatch.comune.queued",
                aoi_id=aoi_id,
                hazard=hazard.value,
                comuni=len(new),
                sends_last_hour=load,
                max_per_hour=gov.max_per_hour,
            )
            continue

        payload = build_comune_payload(
            hazard=hazard,
            aoi_id=aoi_id,
            rows=fresh,
            settings=settings.alert,
            dispatched_at=now,
            pipeline_version="v1-comune",
        )
        outcomes: dict[str, bool] = {}
        if dispatcher is not None:
            outcomes = await dispatcher.dispatch(payload)
        else:
            log.info("alert_dispatch.stub", aoi_id=aoi_id, comuni=len(fresh))
        await insert_aggregates(aggregates, state="sent", channels=outcomes)
        await record_sends(outcomes, kind="alert", aggregates=len(aggregates))
        await insert_many(
            [
                AlertDispatchRow(
                    hazard_type=hazard,
                    cell_id=None,
                    istat_code=r.istat_code,
                    aoi_id=aoi_id,
                    level=level_of(r.value, hazard).value,
                    score=r.value,
                    priority=r.value,
                    channels=outcomes,
                    summary=payload.summary_it,
                )
                for r in fresh
                if r.value is not None
            ]
        )
        sent_total += len(fresh)
        log.info(
            "alert_dispatch.comune.done",
            aoi_id=aoi_id,
            hazard=hazard.value,
            comuni_dispatched=len(fresh),
            outcomes=outcomes,
        )
    return sent_total


__all__ = ["dispatch_comune_alerts"]
