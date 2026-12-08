"""La spedizione dell'allerta pubblica per comune (#884), fuori dal workflow per regione.

Gira nel job orario **dopo** ``compute_and_store_safe(hazard, oggi, 0)``: un
comune che supera la soglia in questo sweep parte in questo sweep, non in
quello dopo. Con ``ALERT__LEVEL=cell`` non si chiama.

* Si spediscono solo i comuni con ``alert`` vero. «Non misurato» (``None``, o
  nessuna riga) non parte mai e non conta come calmo.
* La soglia d'allerta è il ``cutoff`` della regola in vigore (la riga lo
  porta); ``AlertSettings.min_level`` vale solo per le celle.
* Dedup per (comune, pericolo, giorno italiano): un comune-giorno in allerta
  parte una volta, e di nuovo solo se la sua **classe** (``level_of`` sui
  tagli del pericolo) sale oltre quella già spedita. Un valore che sale dentro
  la stessa classe non riparte: ogni sweep ne darebbe uno. Un comune uscito
  col digest conta col punteggio spedito, come una spedizione diretta.
* Gli iscritti Telegram ricevono solo i comuni che passano questa dedup, non
  ogni comune in allerta a ogni sweep.
* Governo del volume come per le celle: sopra il tetto orario del canale più
  carico il giro va in coda (``alert_aggregates`` ``queued``, nessuna riga in
  ``alert_dispatches``); altrimenti esce e si scrive ``sent``.
* Ordine: le righe di ``alert_dispatches`` si scrivono **prima** dell'invio
  (``reserve_comune_dispatches``), i canali e l'aggregato dopo. Un errore del
  database dopo l'invio non fa ripartire il comune a ogni sweep. Un invio
  fallito su **tutti** i canali toglie le righe riservate: il comune riparte
  allo sweep dopo, non resta muto fino a mezzanotte. Un successo parziale
  conta come spedito; senza canali (``{}``, stub) pure.
* Gli aggregati della regola del comune portano ``comune_rule``: la dedup
  legge solo quelli, così una cella in escalation spedita per cella non
  zittisce l'allerta del comune.
* Testo deterministico, nessun LLM.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from limen.config.settings import Settings
from limen.core.comune_alerts import staleness_limit
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import RiskLevel
from limen.data.repos import comune_alerts_repo
from limen.data.repos.alert_aggregates_repo import (
    comuni_max_score_within,
    comuni_queued,
    insert_aggregates,
    record_sends,
    sends_last_hour,
)
from limen.data.repos.alert_dispatches_repo import (
    AlertDispatchRow,
    comune_day_max_sent,
    delete_dispatches,
    reserve_comune_dispatches,
    set_channels,
)
from limen.data.repos.forecast_dispatches_repo import comune_max_sent, record_comune_dispatches
from limen.notifications.comune_payload import (
    build_comune_payload,
    forecast_summary_it,
    level_of,
)
from limen.notifications.governance import ComuneAggregate, rate_limit_verdict

if TYPE_CHECKING:
    from limen.notifications.dispatcher import NotificationDispatcher

log = get_logger(__name__)

_LEVEL_FROM_STRING = {lvl.value: lvl for lvl in RiskLevel}
_RANK = [RiskLevel.None_, RiskLevel.Low, RiskLevel.Moderate, RiskLevel.High, RiskLevel.VeryHigh]


def class_rises(value: float, sent: float | None, hazard: HazardType) -> bool:
    """Vero se la classe di ``value`` è sopra quella del valore già spedito (o niente spedito)."""
    if sent is None:
        return True
    return _RANK.index(level_of(value, hazard)) > _RANK.index(level_of(sent, hazard))


def _aggregate(r: comune_alerts_repo.ComuneAlertRow, hazard: HazardType) -> ComuneAggregate:
    assert r.value is not None
    return ComuneAggregate(
        istat_code=r.istat_code,
        comune=r.name,
        aoi_id=r.aoi_id,
        hazard=hazard,
        max_level=level_of(r.value, hazard),
        max_score=min(max(r.value, 0.0), 1.0),
        # Vincolo `cells_count > 0` (039): un comune in allerta ha almeno una
        # cella misurata nel suo valore.
        cells_count=max(r.cells_measured, 1),
        top_cells=(),
    )


def _telegram_alerts(
    rows: list[comune_alerts_repo.ComuneAlertRow], hazard: HazardType
) -> list[Any]:
    from limen.notifications.telegram_subscribers import ComuneAlert

    out = []
    for r in rows:
        assert r.value is not None
        lv = level_of(r.value, hazard).value
        out.append(ComuneAlert(r.istat_code, r.name, lv, {lv: 1}))
    return out


async def _enqueue_subscribers(
    rows: list[comune_alerts_repo.ComuneAlertRow],
    hazard: HazardType,
    aoi_id: str,
    settings: Settings,
    window: timedelta,
) -> None:
    from limen.notifications import telegram_subscribers

    if not telegram_subscribers.active(settings.notifications.telegram):
        return
    try:
        alerts = _telegram_alerts(rows, hazard)
        await telegram_subscribers.enqueue_comuni(
            alerts,
            hazard=hazard,
            aoi_id=aoi_id,
            map_base_url=settings.alert.map_base_url,
            window=window,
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
    # La stessa soglia d'età della lettura pubblica: una riga vecchia non parte
    # come calma (il calmo non parte mai, solo `alert` vero).
    _, rows = await comune_alerts_repo.fetch_alerts(
        hazard, 0, now=now, only_alerting=True, max_staleness=staleness_limit(hazard)
    )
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
        codes = [r.istat_code for r in aoi_rows]
        sent = dict(await comune_day_max_sent(codes, day=today, hazard=hazard))
        # Un comune accodato e poi spedito dal digest (`alert_aggregates` «sent»
        # senza riga in `alert_dispatches`) oggi è già uscito: conta il suo
        # punteggio come quello di una spedizione diretta, così riparte solo se
        # la classe sale.
        day_start = comune_alerts_repo.day_bounds(today)[0]
        digested = await comuni_max_score_within(
            codes,
            window=now - day_start,
            queue_max_age=timedelta(minutes=gov.digest_max_age_minutes),
            hazard=hazard,
            now=now,
            comune_rule_only=True,
        )
        for code, score in digested.items():
            sent[code] = max(score, sent.get(code, score))
        # Gli iscritti Telegram si accodano PRIMA della dedup degli operatori e
        # del tetto orario, con la loro dedup per chat (`telegram_deliveries`):
        # un invio fallito o un iscritto nuovo ripartono al giro dopo. La
        # finestra è il giorno italiano, come la dedup per comune: niente
        # ripetizione ogni tre ore, e una classe più alta passa comunque.
        await _enqueue_subscribers(aoi_rows, hazard, aoi_id, settings, window=now - day_start)
        fresh = [
            r
            for r in aoi_rows
            if r.value is not None and class_rises(r.value, sent.get(r.istat_code), hazard)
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
                {a.istat_code for a in aggregates if a.istat_code},
                hazard=hazard,
                comune_rule_only=True,
            )
            new = [a for a in aggregates if a.istat_code not in queued]
            await insert_aggregates(new, state="queued", comune_rule=True)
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
        reserved = await reserve_comune_dispatches(
            [
                AlertDispatchRow(
                    hazard_type=hazard,
                    cell_id=None,
                    istat_code=r.istat_code,
                    aoi_id=aoi_id,
                    level=level_of(r.value, hazard).value,
                    score=r.value,
                    priority=r.value,
                    channels={},
                    summary=payload.summary_it,
                )
                for r in fresh
                if r.value is not None
            ]
        )
        outcomes: dict[str, bool] = {}
        if dispatcher is not None:
            outcomes = await dispatcher.dispatch(payload)
        else:
            log.info("alert_dispatch.stub", aoi_id=aoi_id, comuni=len(fresh))
        if outcomes and not any(outcomes.values()):
            log.warning(
                "alert_dispatch.comune.all_channels_failed",
                aoi_id=aoi_id,
                hazard=hazard.value,
                comuni=len(fresh),
                outcomes=outcomes,
            )
            try:
                await delete_dispatches(reserved)
            except Exception as exc:
                log.error(
                    "alert_dispatch.comune.unreserve_failed",
                    aoi_id=aoi_id,
                    hazard=hazard.value,
                    error=str(exc),
                    error_type=type(exc).__name__,
                )
            continue
        try:
            await set_channels(reserved, outcomes)
            await insert_aggregates(aggregates, state="sent", channels=outcomes, comune_rule=True)
            await record_sends(outcomes, kind="alert", aggregates=len(aggregates))
        except Exception as exc:
            # Il messaggio è uscito e la dedup lo sa già (righe riservate):
            # qui si perde solo il conto per canale, non si rimanda.
            log.error(
                "alert_dispatch.comune.record_failed",
                aoi_id=aoi_id,
                hazard=hazard.value,
                error=str(exc),
                error_type=type(exc).__name__,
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


async def dispatch_comune_forecast(
    dispatcher: NotificationDispatcher | None,
    settings: Settings,
    hazard: HazardType,
    horizon_h: int,
    computed_at: datetime,
) -> int:
    """La previsione per comune di una corsa di `forecast_history` (#884).

    Chiamata da `forecast_history` subito dopo `compute_and_store_safe`, con lo
    stesso `computed_at` che quella ha scritto: si leggono le righe di **questa**
    corsa su tutti i giorni (ogni regione ha il suo `target_at`, quindi i giorni
    li dicono le righe e non un calcolo qui). Un comune con più giorni conta
    una volta, col valore più alto e il suo giorno. Rispetta
    ``FORECAST__ENABLED`` come le previsioni per cella. Dedup per (comune,
    giorno della riga, orizzonte) in `forecast_dispatches`, dentro
    ``FORECAST__DEDUP_WINDOW_HOURS``: riparte solo se la classe sale. Nessun
    LLM, nessun governo del volume (una previsione per ciclo di sei ore, come
    per cella).
    """
    if not settings.forecast.enabled:
        log.info("job.forecast.comune.skip", reason="forecast disabled", hazard=hazard.value)
        return 0
    rows = await comune_alerts_repo.fetch_run_alerts(hazard, horizon_h, computed_at)
    rows = [r for r in rows if r.alert is True and r.value is not None]
    if not rows:
        return 0
    from limen.notifications import telegram_subscribers

    valid_at = computed_at + timedelta(hours=horizon_h)
    by_aoi: dict[str, list[comune_alerts_repo.ComuneAlertRow]] = defaultdict(list)
    for r in rows:
        by_aoi[r.aoi_id].append(r)
    sent_total = 0
    for aoi_id, aoi_rows in sorted(by_aoi.items()):
        # Gli iscritti prima della dedup degli operatori, con la loro dedup per
        # chat nella stessa finestra della previsione.
        if telegram_subscribers.active(settings.notifications.telegram):
            try:
                alerts = _telegram_alerts(aoi_rows, hazard)
                await telegram_subscribers.enqueue_comuni(
                    alerts,
                    hazard=hazard,
                    aoi_id=aoi_id,
                    map_base_url=settings.alert.map_base_url,
                    window=timedelta(hours=settings.forecast.dedup_window_hours),
                    forecast=telegram_subscribers.Forecast(horizon_h, valid_at),
                )
            except Exception as exc:
                log.warning(
                    "job.forecast.subscribers.degraded",
                    aoi_id=aoi_id,
                    error=str(exc)[:300],
                    error_type=type(exc).__name__,
                )
        already = await comune_max_sent(
            [(r.istat_code, r.day) for r in aoi_rows],
            horizon_h=horizon_h,
            hazard=hazard,
            window=timedelta(hours=settings.forecast.dedup_window_hours),
        )
        fresh = [
            r
            for r in aoi_rows
            if r.value is not None
            and class_rises(r.value, already.get((r.istat_code, r.day)), hazard)
        ]
        if not fresh:
            log.info("job.forecast.comune.deduped", aoi_id=aoi_id, hazard=hazard.value)
            continue
        payload = build_comune_payload(
            hazard=hazard,
            aoi_id=aoi_id,
            rows=fresh,
            settings=settings.alert,
            dispatched_at=computed_at,
            pipeline_version=f"v1-forecast+{horizon_h}h",
        ).model_copy(
            update={"summary_it": forecast_summary_it(hazard, aoi_id, horizon_h, valid_at, fresh)}
        )
        outcomes: dict[str, bool] = {}
        if dispatcher is not None:
            outcomes = await dispatcher.dispatch(payload)
        if outcomes and not any(outcomes.values()):
            # Come per l'allerta (R32): fallito su tutti i canali non si
            # registra, così la corsa dopo riprova invece di tacere per tutta
            # la finestra. Senza canali (``{}``, stub) conta come spedito.
            log.warning(
                "job.forecast.comune.all_channels_failed",
                aoi_id=aoi_id,
                hazard=hazard.value,
                horizon_h=horizon_h,
                comuni=len(fresh),
                outcomes=outcomes,
            )
            continue
        await record_comune_dispatches(
            [
                (r.istat_code, aoi_id, r.day, level_of(r.value, hazard).value, r.value)
                for r in fresh
                if r.value is not None
            ],
            horizon_h=horizon_h,
            channels=outcomes,
            summary=payload.summary_it,
            hazard=hazard,
        )
        sent_total += len(fresh)
        log.info(
            "job.forecast.comune.dispatched",
            aoi_id=aoi_id,
            hazard=hazard.value,
            horizon_h=horizon_h,
            comuni=len(fresh),
            channels=outcomes,
        )
    return sent_total


__all__ = ["dispatch_comune_alerts", "dispatch_comune_forecast"]
