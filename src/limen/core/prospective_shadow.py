"""La misura prospettica in ombra di una proposta di regola d'allerta (#876). Pura.

Una versione proposta dal laboratorio si attiva solo con la prova
prospettica: misurata **dopo** la proposta, sul periodo sigillato, contro la
regola di riferimento (la versione attiva, o la base dello YAML), sulla
stessa serie di produzione. La serie è il valore grezzo comune-giorno che
`limen-core` scrive in ``comune_alerts`` (orizzonte 0): il massimo delle ore
osservate sulle celle misurate del giorno italiano. Un comune-giorno non
misurato resta ``None`` per entrambe le regole, mai zero.

Le due regole si trasformano come le trasforma la produzione
(``comune_alerts_repo._write``): per il giorno d, la storia dei
``window_days`` giorni prima più d, e la soglia della versione. La recall con
anticipo dimostrato e il carico si leggono come in
``alert_rule_search.make_evaluator``, ma con la soglia della versione e non
con una soglia ricalibrata: si misura quello che verrebbe pubblicato.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from limen.core import alert_rule_search as ars
from limen.core import benchmark as bm
from limen.core.comune_alerts import AlertRuleParams
from limen.core.parameter_promotion import Health, ProspectiveEvidence

ROME = ZoneInfo("Europe/Rome")


def rule_params(params: Mapping[str, Any], base: AlertRuleParams) -> AlertRuleParams:
    """I parametri di una versione come li legge la produzione.

    Il cutoff mancante è quello di base, come in ``active_rule``."""
    return AlertRuleParams.model_validate({**base.model_dump(), **params})


def measurement_start(proposed_at: datetime, sealed_from: date) -> datetime:
    """Il primo istante misurato: il giorno italiano dopo la proposta, non prima del sigillato."""
    first = max(bm.giorno_italiano(proposed_at) + timedelta(days=1), sealed_from)
    return datetime.combine(first, time.min, tzinfo=ROME)


def production_transform(
    series: bm.Serie, params: AlertRuleParams
) -> dict[str, dict[date, float | None]]:
    """La serie trasformata giorno per giorno come in produzione.

    Per ``max``, ``mean`` e ``day`` coincide con ``apply_rule`` sull'intera
    serie (la finestra non va oltre la storia che la produzione rilegge); per
    ``ewma`` no, perché la produzione rilegge solo ``window_days`` giorni di
    storia e lo stato riparte da lì: giorno per giorno."""
    rule = ars.normalize(params.model_dump(exclude={"cutoff"}))
    if params.aggregation != "ewma":
        return ars.apply_rule(series, rule)
    out: dict[str, dict[date, float | None]] = {}
    for comune, per_day in series.items():
        dest: dict[date, float | None] = {}
        for d in per_day:
            history = {
                g: per_day[g]
                for k in range(params.window_days + 1)
                if (g := d - timedelta(days=k)) in per_day
            }
            dest[d] = ars.apply_rule({comune: history}, rule)[comune][d]
        out[comune] = dest
    return out


def counted_events(
    events: Sequence[bm.EventoVero], days: Sequence[date], first: date
) -> list[bm.EventoVero]:
    """Gli eventi dei giorni misurati, senza gli episodi iniziati prima.

    Un episodio a cavallo del primo giorno esce tutto, come ``escluso`` nel
    catalogo del benchmark: metà episodio prima della proposta non è
    prospettico."""
    kept = set(days)
    before = {e.episodio for e in events if e.giorno < first}
    return [e for e in events if e.giorno in kept and e.episodio not in before]


def evaluation_days(series: bm.Serie, since: datetime) -> list[date]:
    first = bm.giorno_italiano(since)
    return sorted({g for pg in series.values() for g in pg if g >= first})


def _read(
    series: bm.Serie,
    params: AlertRuleParams,
    counted: Sequence[bm.EventoVero],
    events: Sequence[bm.EventoVero],
    days: Sequence[date],
    p: bm.Protocollo,
) -> bm.Valutazione:
    return bm.valuta(
        production_transform(series, params),
        counted,
        params.cutoff,
        days,
        p.finestra_giorni,
        events,
    )


def shadow_readings(
    series: bm.Serie,
    proposed: AlertRuleParams,
    reference: AlertRuleParams,
    events: Sequence[bm.EventoVero],
    since: datetime,
    p: bm.Protocollo,
) -> tuple[bm.Valutazione, bm.Valutazione, list[date]]:
    """Le due regole lette sugli stessi giorni (da ``since``) e sugli stessi comuni."""
    days = evaluation_days(series, since)
    counted = counted_events(events, days, bm.giorno_italiano(since))
    return (
        _read(series, proposed, counted, events, days, p),
        _read(series, reference, counted, events, days, p),
        days,
    )


def _lead_recall(v: bm.Valutazione, params: AlertRuleParams) -> float | None:
    return ars.RuleReading(params.model_dump(), params.cutoff, v, 0).lead_recall


def evidence_for(
    series: bm.Serie,
    proposed: AlertRuleParams,
    reference: AlertRuleParams,
    events: Sequence[bm.EventoVero],
    since: datetime,
) -> ProspectiveEvidence:
    """L'evidenza prospettica della proposta contro il riferimento, dai giorni da ``since``.

    ``series`` può partire prima di ``since``: quei giorni servono da storia
    alla regola e alla finestra d'anticipo degli eventi, ma non si misurano.
    Gli eventi contati sono quelli giudicabili con anticipo (come nel gate
    della ricerca), uguali per le due regole, che non riempiono i buchi."""
    p = bm.protocollo()
    new, ref, _days = shadow_readings(series, proposed, reference, events, since, p)
    judged = ars.judged(new)
    return ProspectiveEvidence(
        events=len(judged),
        episodes=len({e.evento.episodio for e in judged}),
        lead_recall=_lead_recall(new, proposed),
        reference_lead_recall=_lead_recall(ref, reference),
        load=new.carico,
        reference_load=ref.carico,
        measured_from=since,
    )


def active_health(
    states: Mapping[str, Mapping[date, bool | None]],
    series: bm.Serie,
    previous: AlertRuleParams,
    events: Sequence[bm.EventoVero],
    first: date,
) -> Health:
    """La versione attiva contro la precedente, dai giorni che essa stessa ha scritto.

    ``states`` sono gli stati d'allerta che la produzione ha pubblicato con la
    versione attiva (solo le sue righe); la precedente si applica in ombra sul
    valore grezzo ``series`` degli stessi comuni-giorno, con la sua soglia.
    Un comune-giorno non misurato resta ``None`` per entrambe, mai calmo, e
    gli episodi iniziati prima di ``first`` escono interi."""
    live: bm.Serie = {
        c: {d: None if a is None else float(a) for d, a in per_day.items()}
        for c, per_day in states.items()
    }
    days = sorted({d for per_day in live.values() for d in per_day})
    counted = counted_events(events, days, first)
    shadowed = production_transform(series, previous)
    prior: bm.Serie = {
        c: {d: None if v is None else shadowed.get(c, {}).get(d) for d, v in per_day.items()}
        for c, per_day in live.items()
    }
    p = bm.protocollo()
    now = bm.valuta(live, counted, 0.5, days, p.finestra_giorni, events)
    before = bm.valuta(prior, counted, previous.cutoff, days, p.finestra_giorni, events)
    judged = ars.judged(now)
    return Health(
        events=len(judged),
        episodes=len({e.evento.episodio for e in judged}),
        lead_recall=ars.RuleReading({}, None, now, 0).lead_recall,
        previous_lead_recall=ars.RuleReading({}, None, before, 0).lead_recall,
        load=now.carico,
        previous_load=before.carico,
        days=len({d for per_day in live.values() for d, v in per_day.items() if v is not None}),
    )


__all__ = [
    "active_health",
    "counted_events",
    "evaluation_days",
    "evidence_for",
    "measurement_start",
    "production_transform",
    "rule_params",
    "shadow_readings",
]
