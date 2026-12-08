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
from limen.core.parameter_promotion import ProspectiveEvidence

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
    serie; per ``ewma`` no, perché la produzione rilegge solo
    ``window_days`` giorni di storia e lo stato riparte da lì."""
    rule = ars.normalize(params.model_dump(exclude={"cutoff"}))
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


def evaluation_days(series: bm.Serie, since: datetime) -> list[date]:
    first = bm.giorno_italiano(since)
    return sorted({g for pg in series.values() for g in pg if g >= first})


def _read(
    series: bm.Serie,
    params: AlertRuleParams,
    events: Sequence[bm.EventoVero],
    days: Sequence[date],
    p: bm.Protocollo,
) -> bm.Valutazione:
    kept = set(days)
    return bm.valuta(
        production_transform(series, params),
        [e for e in events if e.giorno in kept],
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
    return _read(series, proposed, events, days, p), _read(series, reference, events, days, p), days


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
        measured_from=since,
    )


__all__ = [
    "evaluation_days",
    "evidence_for",
    "measurement_start",
    "production_transform",
    "rule_params",
    "shadow_readings",
]
