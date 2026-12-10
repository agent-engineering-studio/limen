"""``limen production-check`` — la produzione contro il cancello di #712 (#891, #978).

In sola lettura, sui dati di produzione di una finestra:

* **presi**: per ogni coppia evento-comune, l'anticipo sopra lo sfondo misurato
  sulle sole celle di quel comune (``anticipo.sql``), mai l'anticipo di un
  evento propagato a tutti i suoi comuni. Un comune conta una volta: preso,
  mancato o **ambiguo** se i suoi eventi discordano. Un evento senza codice
  ISTAT è «non attribuibile» e resta fuori dal conto, senza record fittizi.
  La quota è esatta, con l'intervallo delle due ipotesi sugli ambigui;
* **carico**: comuni-giorno ≥ Moderato per orizzonte (+24, +48, +72 h e la
  loro unione), con numeratore, denominatore e giorni (``carico_giorni.sql``).
  Il cancello legge l'orizzonte di ``config/lab_checks.yaml``; gli altri si
  mostrano senza cambiare la soglia. Le corse «cieche» (regola ``outage``),
  quelle provatamente guaste (``faulty_runs``) e quelle in
  ``LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS`` escono prima di sommare;
* **sensibilità**: il carico sulle stesse date con e senza ogni emissione
  guasta; vicino al tetto, anche sui giorni civili interi della finestra;
* **copertura**: primo e ultimo giorno, giorni valutati, giorni esclusi con
  il motivo;
* **esito**: GO, NO-GO o ``inconclusive`` contro il cancello, nel blocco
  ``evidence`` (``core/lab_evidence.py``);
* **allerta per comune contro per cella**: un confronto osservato
  all'orizzonte zero, separato dal carico previsto, dal primo giorno intero
  dopo il primo sweep valido della prova. Solo una raccomandazione: nessun
  cambio di ``ALERT__LEVEL`` è autorizzato da qui.

Non cambia soglie né impostazioni, non chiama modelli, non spedisce niente.

Variabili:

* ``LIMEN_PRODUCTION_CHECK_HAZARD`` — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_PRODUCTION_CHECK_WINDOW`` — una finestra con nome di
  ``config/lab_checks.yaml`` (``official_712``, ``short_891``);
* ``LIMEN_PRODUCTION_CHECK_FROM`` / ``_TO`` — ISO 8601 (default: gli ultimi
  ``default_days`` giorni civili interi fino alla mezzanotte di oggi);
* ``LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS`` — id di ``job_runs`` separati da virgola.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.api.jobs.ids import JOB_HOURLY_MONITORING
from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR
from limen.core import lab_checks as lc
from limen.core import lab_evidence
from limen.core.catalogo_verita import Configurazione, Segnalazione, configurazione
from limen.core.event_corrections import Correction
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import build_catalogue
from limen.core.verifiche.esito import anticipo_sopra_fondo, esito
from limen.data.db import acquire, lifespan_pool
from limen.data.repos import anticipo_repo, carico_repo, comune_alerts_repo, event_corrections_repo
from limen.data.repos.verifiche_eventi_repo import RigaVerifica, elenca

log = get_logger(__name__)

#: Il carico per orizzonte e giorno valutato: 0 è l'unione degli orizzonti.
PerDay = Mapping[int, Mapping[date, int]]

#: Le fonti con cui il catalogo della verità legge una verifica
#: (``catalogo_verita_repo``): una frana dalla sua riga di ``landslide_events``
#: (``stampa:<slug>``), gli altri pericoli per comune (``<slug>:<istat>``).
_LANDSLIDE_SOURCE = "stampa"
_PRESS_SOURCE = "cronaca"


def _parse_dt(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def window_from_env(
    now: datetime, cfg: lc.ProductionCheck
) -> tuple[datetime, datetime, str | None]:
    """``(inizio, fine, nome)``: la finestra con nome vince su ``_FROM`` / ``_TO``."""
    name = os.getenv("LIMEN_PRODUCTION_CHECK_WINDOW", "").strip() or None
    if name is not None:
        w = cfg.windows[name]
        return w.start, w.end, name
    start_raw = os.getenv("LIMEN_PRODUCTION_CHECK_FROM", "").strip()
    end_raw = os.getenv("LIMEN_PRODUCTION_CHECK_TO", "").strip()
    default_start, default_end = lc.default_window(now, cfg.default_days)
    if not end_raw:
        return (_parse_dt(start_raw) if start_raw else default_start), default_end, None
    end = _parse_dt(end_raw)
    start = _parse_dt(start_raw) if start_raw else end - timedelta(days=cfg.default_days)
    return start, end, None


def excluded_from_env() -> list[int]:
    raw = os.getenv("LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS", "")
    return sorted({int(p) for p in raw.split(",") if p.strip()})


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _ore(x: float | None) -> str:
    return "—" if x is None else f"{x:.1f} h"


def coverage(
    days: list[date],
    evaluated: Sequence[date],
    runs: list[lc.ForecastRun],
    excluded: Mapping[int, str],
) -> dict[str, Any]:
    """Pure: i giorni della finestra valutati e, per gli altri, il motivo."""
    valutati = set(evaluated) & set(days)
    esclusi: list[dict[str, Any]] = []
    for d in days:
        if d in valutati:
            continue
        perche = [
            f"corsa {r.id} ({r.started_at:%d/%m %H:%M} UTC) esclusa: {excluded[r.id]}"
            for r in runs
            if r.id in excluded and d in lc.target_days(r.started_at)
        ]
        esclusi.append(
            {
                "day": d.isoformat(),
                "reason": "; ".join(perche)
                or "nessuna corsa previsionale riuscita, o righe tutte non misurate",
            }
        )
    return {
        "first_day": min(valutati).isoformat() if valutati else None,
        "last_day": max(valutati).isoformat() if valutati else None,
        "days_in_window": len(days),
        "days_evaluated": len(valutati),
        "days_excluded": esclusi,
    }


def _window_days(per_day: PerDay, h: int, days: Sequence[date]) -> dict[date, int]:
    """Il carico per giorno di un orizzonte, solo dentro la finestra."""
    dentro = set(days)
    return {d: n for d, n in per_day.get(h, {}).items() if d in dentro}


def sensitivity(
    comuni: int, gate: PerDay, with_faulty: PerDay, days: Sequence[date]
) -> list[dict[str, Any]]:
    """Pure: il carico sulle **stesse date** senza e con le emissioni guaste.

    Le date sono quelle valutate in tutti e due i conti: un giorno che esiste
    solo grazie a una corsa guasta non entra nel confronto."""
    out = []
    for h in lc.HORIZONS:
        senza = _window_days(gate, h, days)
        con = _window_days(with_faulty, h, days)
        stesse = sorted(set(senza) & set(con))
        a = lc.load_on(comuni, senza, h, stesse)
        b = lc.load_on(comuni, con, h, stesse)
        out.append(
            {
                **a.as_dict(),
                "same_days": [d.isoformat() for d in stesse],
                "without_faulty": {"numerator": a.numerator, "share": a.share},
                "with_faulty": {"numerator": b.numerator, "share": b.share},
            }
        )
    return out


def full_days(comuni: int, gate: PerDay, window: lc.NamedWindow | None) -> dict[str, Any] | None:
    """Pure: il carico sui soli giorni civili interi della finestra (``full_days``)."""
    if window is None or window.full_days is None:
        return None
    primo, ultimo = window.full_days
    giorni = [primo + timedelta(days=i) for i in range((ultimo - primo).days + 1)]
    return {
        "from": primo.isoformat(),
        "to": ultimo.isoformat(),
        "days_in_range": len(giorni),
        "horizons": [lc.load_on(comuni, gate.get(h, {}), h, giorni).as_dict() for h in lc.HORIZONS],
    }


def _events_unverifiable(pairs: Sequence[lc.PairEvidence], hit_window_hours: float) -> int:
    """Gli eventi che non hanno una sola coppia verificabile."""
    stati: dict[str, set[str]] = {}
    for p in pairs:
        stati.setdefault(p.slug, set()).add(lc.pair_status(p, hit_window_hours))
    return sum(1 for s in stati.values() if s == {"unverifiable"})


def measure(
    *,
    hazard: HazardType,
    start: datetime,
    end: datetime,
    pairs: Sequence[lc.PairEvidence],
    unattributable: Sequence[str],
    comuni: int,
    load_gate: PerDay,
    load_with_faulty: PerDay | None,
    runs: list[lc.ForecastRun],
    excluded: Mapping[int, str],
    faulty: Mapping[int, str],
    alert_days: Sequence[lc.AlertDay] | None,
    alert_start_day: date | None,
    cfg: lc.ProductionCheck,
    window_name: str | None = None,
    release: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Pure: dalle misure lette alle metriche del report, esito compreso.

    ``evidence`` è il contratto versionato di #978; i campi di prima
    (``anticipated``, ``load.all_horizons``, ``load.plus24``, ``gate``)
    restano per i lettori dei report vecchi."""
    days = lc.window_days(start, end)
    window = cfg.windows.get(window_name) if window_name else None
    summaries = lc.comune_summaries(pairs, cfg.hit_window_hours)
    a = lc.anticipated_summary(summaries, len(unattributable))
    horizons = {h: lc.load_on(comuni, _window_days(load_gate, h, days), h) for h in lc.HORIZONS}
    gated = horizons[lc.GATE_HORIZON[cfg.gate.load_horizon]]
    criteria = [lc.load_criterion(gated, cfg), lc.anticipated_criterion(a, cfg)]
    # Le quote che gli obiettivi leggono (`config/lab_objectives.yaml`): `None`
    # dove il criterio stesso è inconcludente (pochi comuni, ambigui a cavallo,
    # pochi giorni), e per i presi l'ipotesi peggiore sugli ambigui. Un campione
    # che il controllo non sa giudicare non diventa mai «raggiunto».
    anticipated_gated = None if criteria[1].outcome == "inconclusive" else a.low
    plus24_gated = (
        None
        if lc.load_criterion(horizons[24], cfg).outcome == "inconclusive"
        else horizons[24].share
    )
    verdict = lc.production_outcome(criteria)
    excluded_runs = [
        {"id": r.id, "started_at": r.started_at.isoformat(), "reason": excluded[r.id]}
        for r in runs
        if r.id in excluded
    ] + [
        {"id": i, "started_at": None, "reason": excluded[i]}
        for i in sorted(excluded)
        if i not in {r.id for r in runs}
    ]
    cov = coverage(days, gated.days, runs, excluded)
    near = gated.share is not None and abs(gated.share - cfg.gate.max_load_share) <= cfg.near_margin
    metrics: dict[str, Any] = {
        "hazard": hazard.value,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "window": {
            "name": window_name,
            "label": window.label if window else "finestra da variabili d'ambiente",
            "civil_days": "Europe/Rome",
        },
        "outcome": verdict.outcome,
        "reasons": list(verdict.reasons),
        "anticipated": {
            "comuni_anticipated": a.hits,
            "comuni_missed": a.misses,
            "comuni_ambiguous": a.ambiguous,
            "comuni_verifiable": a.denominator,
            "comuni_unverifiable": a.unverifiable_comuni,
            "share": a.share,
            "share_low": a.low,
            "share_high": a.high,
            "share_gated": anticipated_gated,
            "assumptions": (
                "share: presi / (presi + mancati), senza gli ambigui; share_low: "
                "ambigui mancati; share_high: ambigui presi; share_gated: share_low, "
                "None se il criterio è inconcludente"
            ),
            "events_unattributable": list(unattributable),
            "events_unverifiable": _events_unverifiable(pairs, cfg.hit_window_hours),
            "hit_window_hours": cfg.hit_window_hours,
            "comuni": [
                {"istat_code": c.istat_code, "status": c.status, "events": list(c.events)}
                for c in summaries
            ],
        },
        # Diagnostico, non sostituisce il risultato per comune.
        "events": [
            {
                "slug": p.slug,
                "istat_code": p.istat_code,
                "esito": p.esito,
                "lead_hours": p.lead_hours,
                "status": lc.pair_status(p, cfg.hit_window_hours),
                "reason": p.reason,
            }
            for p in pairs
        ],
        "load": {
            "gate_horizon": cfg.gate.load_horizon,
            "all_horizons": horizons[0].as_dict(),
            "plus24": {**horizons[24].as_dict(), "share_gated": plus24_gated},
            "horizons": [horizons[h].as_dict() for h in lc.HORIZONS],
        },
        "sensitivity": None
        if load_with_faulty is None
        else {
            "faulty_runs": [{"id": i, "reason": r} for i, r in sorted(faulty.items())],
            "horizons": sensitivity(comuni, load_gate, load_with_faulty, days),
        },
        "full_days": full_days(comuni, load_gate, window) if near else None,
        "coverage": cov,
        "runs": {"seen": len(runs), "excluded": excluded_runs},
    }
    if alert_days is not None:
        metrics["alert_level"] = lc.alert_level_summary(alert_days, alert_start_day, cfg)
    if hazard.value in cfg.gate.hazards:
        # `gate.outcome`: il gate che il decisore AI legge (`lab_review.declares_gate`).
        metrics["gate"] = {
            **cfg.gate.model_dump(exclude={"hazards"}),
            "outcome": verdict.outcome,
            "reasons": list(verdict.reasons),
        }
    metrics["evidence"] = lab_evidence.evidence(
        check=f"production-check:{hazard.value}",
        window_from=start,
        window_to=end,
        civil_days="Europe/Rome",
        config=lab_evidence.config_version([lc.config_path()]),
        release=release or {},
        data={
            "events": (
                "verifiche_eventi attraverso build_catalogue con event_corrections, "
                "anticipo per comune (anticipo.sql)"
            ),
            "load": "risk_assessments (+24/+48/+72 h, corse riuscite; carico_giorni.sql)",
            "window": window_name,
            "model_versions": (release or {}).get("model_versions", {}),
        },
        counts={
            "comuni_anticipated": a.hits,
            "comuni_missed": a.misses,
            "comuni_ambiguous": a.ambiguous,
            "events_unattributable": len(unattributable),
            "load_numerator": gated.numerator,
            "load_denominator": gated.denominator,
            "load_days": len(gated.days),
            "load_horizon": cfg.gate.load_horizon,
        },
        coverage={k: cov[k] for k in ("first_day", "last_day", "days_in_window", "days_evaluated")},
        exclusions=[{"kind": "day", **d} for d in cov["days_excluded"]]
        + [{"kind": "forecast_run", **r} for r in excluded_runs]
        + [{"kind": "event", "slug": s, "reason": "senza codice ISTAT"} for s in unattributable],
        criteria=criteria,
    )
    return metrics


_ESITO = {"GO": "**GO**", "NO-GO": "**NO-GO**", "inconclusive": "**inconcludente**"}
_STATO = {
    "hit": "preso",
    "miss": "mancato",
    "ambiguous": "ambiguo",
    "unverifiable": "non verificabile",
}


def _load_rows(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    return [
        f"| {x['horizon']} | {x['numerator']} | {x['denominator']} | {x['days']} "
        f"| {_pct(x['share'])} |"
        for x in rows
    ]


def report_body(m: dict[str, Any]) -> str:
    a, lo, cov, g = m["anticipated"], m["load"], m["coverage"], m.get("gate")
    w = m["window"]
    if g is None:
        cancello = [
            "Misura pura: il cancello di #712 è delle frane, qui nessun GO/NO-GO "
            f"(contro le stesse soglie sarebbe {_ESITO[m['outcome']]}).",
            "",
        ]
    else:
        cancello = [
            f"Esito contro il cancello di #712: {_ESITO[m['outcome']]}"
            + (f" — {'; '.join(m['reasons'])}" if m["reasons"] else ""),
            "",
            f"Cancello: presi ≥ {g['min_anticipated_share']:.0%} entro "
            f"{a['hit_window_hours']:g} h, carico ≤ {g['max_load_share']:.0%} "
            f"({'solo +24 h' if g['load_horizon'] == 'plus24' else 'tutti gli orizzonti'}).",
            "",
        ]
    lines = [
        f"# Verifica di produzione · {m['hazard']}",
        "",
        f"{w['label']}: {m['from']} → {m['to']} (giorni civili italiani). "
        "La finestra ufficiale di #712 e quella breve del job #891 non sono "
        "equivalenti. In sola lettura: nessuna soglia né impostazione cambia.",
        "",
        *cancello,
        "## Presi (per comune ISTAT)",
        "",
        f"- Presi **{a['comuni_anticipated']}**, mancati {a['comuni_missed']}, "
        f"ambigui {a['comuni_ambiguous']}, non verificabili {a['comuni_unverifiable']}",
        f"- Quota esatta {_pct(a['share'])}; con gli ambigui fra {_pct(a['share_low'])} "
        f"e {_pct(a['share_high'])} ({a['assumptions']})",
        "- Eventi non attribuibili a un comune (senza codice ISTAT): "
        f"{len(a['events_unattributable'])}"
        + (f" — {', '.join(a['events_unattributable'])}" if a["events_unattributable"] else ""),
        "",
        "| evento | comune | esito | anticipo sopra lo sfondo | stato |",
        "|---|---|---|---|---|",
        *[
            f"| {e['slug']} | {e['istat_code']} | {e['esito']} | {_ore(e['lead_hours'])} "
            f"| {_STATO[e['status']]} |"
            for e in m["events"]
        ],
        "",
        "Il risultato per evento è diagnostico: il cancello conta i comuni.",
        "",
        "## Carico (comuni-giorno ≥ Moderato)",
        "",
        "| orizzonte | comuni-giorno sopra | comuni-giorno | giorni | quota |",
        "|---|---|---|---|---|",
        *_load_rows(lo["horizons"]),
        "",
        f"Il cancello legge `{lo['gate_horizon']}`; gli altri orizzonti si mostrano "
        "senza cambiare il tetto.",
        "",
    ]
    s = m.get("sensitivity")
    if s:
        lines += [
            "## Sensibilità all'emissione guasta (stesse date)",
            "",
            *[f"- corsa {f['id']}: {f['reason']}" for f in s["faulty_runs"]],
            "",
            "| orizzonte | giorni | senza la corsa | con la corsa |",
            "|---|---|---|---|",
            *[
                f"| {x['horizon']} | {x['days']} | {x['without_faulty']['numerator']}/"
                f"{x['denominator']} ({_pct(x['without_faulty']['share'])}) | "
                f"{x['with_faulty']['numerator']}/{x['denominator']} "
                f"({_pct(x['with_faulty']['share'])}) |"
                for x in s["horizons"]
            ],
            "",
        ]
    fd = m.get("full_days")
    if fd:
        lines += [
            f"## Giorni civili interi {fd['from']} → {fd['to']} (carico vicino al tetto)",
            "",
            "| orizzonte | comuni-giorno sopra | comuni-giorno | giorni | quota |",
            "|---|---|---|---|---|",
            *_load_rows(fd["horizons"]),
            "",
        ]
    lines += [
        "## Copertura",
        "",
        f"- Primo e ultimo giorno valutato: {cov['first_day'] or '—'} → {cov['last_day'] or '—'}",
        f"- Giorni valutati: {cov['days_evaluated']} su {cov['days_in_window']}",
    ]
    lines += [f"- {d['day']} escluso: {d['reason']}" for d in cov["days_excluded"]]
    esclusi = m["runs"]["excluded"]
    lines += [
        f"- Corse previsionali viste: {m['runs']['seen']}, escluse: {len(esclusi)}",
        *[f"  - corsa {r['id']}: {r['reason']}" for r in esclusi],
        "",
    ]
    al = m.get("alert_level")
    if al is not None:
        primo_giro = al["first_round_notifications"]
        lines += [
            "## Allerta per comune o per cella (osservata, orizzonte zero)",
            "",
            f"- Dal {al['start_day'] or '—'}: {al['days']} giorni misurati "
            f"(ne servono {al['days_required']})",
            f"- Per comune: {al['comune_alerts']} comuni-giorno su {al['measured']} misurati "
            f"({_pct(al['comune_share'])})",
            f"- Per cella (spedite, riportate al comune): {al['cell_alerts']} "
            f"({_pct(al['cell_share'])})",
            "- Notifiche stimate al primo giro (non spedite): "
            f"{'—' if primo_giro is None else primo_giro}",
            f"- Raccomandazione per `ALERT__LEVEL`: **{al['recommendation']}** "
            "(solo una raccomandazione: nessun cambio è autorizzato da questo controllo)",
            "",
        ]
    return "\n".join(lines)


def release() -> dict[str, Any]:
    """La release che ha misurato: versione, commit e ``model_version`` per pericolo."""
    p = provenienza.provenienza()
    return {"limen": p["limen"], "commit": p["commit"], "model_versions": p["versioni"]}


@dataclass(frozen=True, slots=True)
class EventPair:
    """Un evento in uno dei suoi comuni, come lo dice il catalogo corretto."""

    slug: str
    istat_code: str
    evento_at: datetime
    precisione_ora: str | None


def _reports_of(r: RigaVerifica) -> list[Segnalazione]:
    """Le segnalazioni di una verifica con l'identità del catalogo della verità.

    Una frana è un evento solo (``stampa:stampa:<slug>``), nel suo primo
    comune; gli altri pericoli hanno una segnalazione per comune. La regione
    non serve qui: la porta la correzione di comune."""
    if r.hazard is HazardType.LANDSLIDE:
        comuni: Sequence[str] = r.comuni[:1]
        source, keys = _LANDSLIDE_SOURCE, [f"{_LANDSLIDE_SOURCE}:{r.slug}"]
    else:
        comuni = list(dict.fromkeys(r.comuni))
        source, keys = _PRESS_SOURCE, [f"{r.slug}:{istat}" for istat in comuni]
    return [
        Segnalazione(r.hazard, source, key, r.evento_at, istat, "", r.precisione_ora, None)
        for key, istat in zip(keys, comuni, strict=True)
    ]


def _slug_of(source: str, key: str) -> str:
    if source == _LANDSLIDE_SOURCE:
        return key.removeprefix(f"{_LANDSLIDE_SOURCE}:")
    return key.rsplit(":", 1)[0]


def corrected_pairs(
    righe: Sequence[RigaVerifica],
    hazard: HazardType,
    start: datetime,
    end: datetime,
    corrections: Sequence[Correction],
    cfg: Configurazione,
) -> tuple[list[EventPair], list[str]]:
    """Pure: le coppie evento-comune della finestra, lette attraverso
    ``build_catalogue`` con le correzioni di ``event_corrections``.

    Data, comune e doppione corretti valgono come nel catalogo: un evento
    spostato fuori dalla finestra esce, uno spostato dentro entra (per questo
    ``righe`` sono tutte le verifiche, non solo quelle della finestra), un
    doppione si fonde nel suo evento e non conta due volte. Una frana col
    comune corretto sta in quel solo comune; senza (o riportata al primo), in
    tutti i suoi. Un evento senza codici ISTAT è non attribuibile e il
    catalogo non lo vede."""
    mine = [r for r in righe if r.hazard is hazard]
    by_slug = {r.slug: r for r in mine}
    reports = [s for r in mine if r.comuni for s in _reports_of(r)]
    pairs: list[EventPair] = []
    for e in build_catalogue(reports, cfg, corrections=corrections):
        if not start <= e.quando <= end:
            continue
        slug = _slug_of(e.fonte, e.chiave)
        comuni: Sequence[str] = [e.istat]
        if e.fonte == _LANDSLIDE_SOURCE and e.istat == by_slug[slug].comuni[0]:
            comuni = list(dict.fromkeys(by_slug[slug].comuni))
        pairs.extend(EventPair(slug, istat, e.quando, e.precisione_ora) for istat in comuni)
    pairs.sort(key=lambda p: (p.evento_at, p.slug, p.istat_code))
    unattributable = [r.slug for r in mine if not r.comuni and start <= r.evento_at <= end]
    return pairs, unattributable


async def pairs_of(
    coppie: Sequence[EventPair], hazard: HazardType, escluse: Sequence[int] = ()
) -> list[lc.PairEvidence]:
    """Ogni evento in ogni suo comune, misurato sulle celle di quel comune.

    La tolleranza è quella della registrazione (``anticipo_repo.tolleranza_per``).
    Le corse ``escluse`` sono le stesse tolte dal carico: i due criteri del
    cancello si misurano sulle stesse corse."""
    pairs: list[lc.PairEvidence] = []
    for c in coppie:
        misura = await anticipo_repo.misura(
            comuni=[c.istat_code],
            hazard=hazard,
            evento_at=c.evento_at,
            tolleranza_ore=anticipo_repo.tolleranza_per(c.precisione_ora),
            escluse=escluse,
        )
        esito_comune, motivo = esito(misura)
        sopra = anticipo_sopra_fondo(misura)
        pairs.append(
            lc.PairEvidence(
                slug=c.slug,
                istat_code=c.istat_code,
                esito=esito_comune,
                lead_hours=None if sopra is None else sopra[0],
                reason=motivo,
            )
        )
    return pairs


async def _corrections() -> list[Correction]:
    """Il registro delle correzioni, in una transazione di sola lettura."""
    async with acquire() as conn, conn.transaction(readonly=True):
        corrections, invalid = await event_corrections_repo.load(conn)
    if invalid:
        log.warning("production_check.corrections_invalid", ids=invalid)
    return corrections


def alert_start_day(first_sweep: datetime | None) -> date | None:
    """Il primo giorno civile intero dopo il primo sweep valido della prova."""
    if first_sweep is None:
        return None
    return first_sweep.astimezone(lc.ROME).date() + timedelta(days=1)


async def run() -> int:
    cfg = lc.config().production_check
    hazard = HazardType(os.getenv("LIMEN_PRODUCTION_CHECK_HAZARD", "").strip() or "landslide")
    now = datetime.now(UTC)
    start, end, window_name = window_from_env(now, cfg)
    manual = excluded_from_env()
    rule = cfg.outage.get(hazard.value)
    # L'ultimo istante prima della fine: i giorni civili sono quelli fino a lì.
    al = end - timedelta(microseconds=1)
    oggi = now.astimezone(lc.ROME).date()
    async with lifespan_pool():
        runs = [
            lc.ForecastRun(*r)
            for r in await carico_repo.forecast_runs(
                hazard,
                dal=start,
                al=al,
                caine_norm=rule.caine_norm if rule else None,
                soil_factor=rule.soil_factor if rule else None,
            )
        ]
        excluded: dict[int, str] = dict.fromkeys(manual, "esclusa a mano")
        faulty: dict[int, str] = {}
        for r in runs:
            for f in cfg.faulty_runs:
                if lc.matches_faulty(r.started_at, f):
                    faulty[r.id] = f.reason
                    excluded.setdefault(r.id, f"emissione guasta: {f.reason}")
            if lc.is_outage(r, rule):
                excluded.setdefault(
                    r.id,
                    f"pioggia neutra e `measured` NULL su {r.neutral_rows} righe di {r.rows}",
                )
        # Tutte le verifiche: una data corretta può portare un evento dentro la finestra.
        coppie, unattributable = corrected_pairs(
            await elenca(), hazard, start, end, await _corrections(), configurazione()
        )
        pairs = await pairs_of(coppie, hazard, sorted(excluded))
        gate = await carico_repo.per_giorno(hazard, dal=start, al=al, escluse=sorted(excluded))
        with_faulty = (
            await carico_repo.per_giorno(
                hazard, dal=start, al=al, escluse=sorted(set(excluded) - set(faulty))
            )
            if faulty
            else None
        )
        first_day: date | None
        if cfg.alert_level_start is not None:
            first_day = alert_start_day(
                await comune_alerts_repo.first_run_after(
                    JOB_HOURLY_MONITORING, hazard, cfg.alert_level_start
                )
            )
        else:
            first_day = oggi - timedelta(days=cfg.alert_level_days)
        alert_days = (
            [
                lc.AlertDay(*row)
                for row in await comune_alerts_repo.load_comparison(hazard, first_day, oggi)
            ]
            if first_day is not None and first_day < oggi
            else []
        )
    metrics = measure(
        hazard=hazard,
        start=start,
        end=end,
        pairs=pairs,
        unattributable=unattributable,
        comuni=gate.comuni,
        load_gate=gate.sopra,
        load_with_faulty=None if with_faulty is None else with_faulty.sopra,
        runs=runs,
        excluded=excluded,
        faulty=faulty,
        alert_days=alert_days,
        alert_start_day=first_day,
        cfg=cfg,
        window_name=window_name,
        release=release(),
    )
    name = f"production_check_{hazard.value}_{start:%Y%m%d}_{end:%Y%m%d}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(REPORTS_DIR / f"{name}.md", report_body(metrics))
    log.info(
        "production_check.done",
        hazard=hazard.value,
        outcome=metrics["outcome"],
        window=window_name,
        pairs=len(pairs),
        excluded_runs=len(excluded),
        report=str(report),
    )
    return 0


__all__ = [
    "EventPair",
    "alert_start_day",
    "corrected_pairs",
    "coverage",
    "excluded_from_env",
    "full_days",
    "measure",
    "pairs_of",
    "release",
    "report_body",
    "run",
    "sensitivity",
    "window_from_env",
]
