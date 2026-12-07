"""``limen failure-report`` — perché Limen ha mancato un evento, o ha
allertato dove non risulta niente (#832). Sola lettura.

Per ogni evento del registro delle verifiche (``verifiche_eventi``) dice quale
termine del breakdown ha tenuto il punteggio sotto la classe che contava —
la pioggia, il dato mancante, il terreno, il fondo, la soglia — dalla misura
congelata, quindi anche dopo la retention. Per ogni comune-giorno con
un'allerta e nessun evento noto dice cosa l'ha spinta. La tassonomia è in
:mod:`limen.core.failure_intelligence`: deterministica, nessun LLM, nessuna
scrittura nel database (le letture sono transazioni ``readonly`` e qui non
si applicano migrazioni).

Escono il report Markdown con la provenienza e il dossier JSON, un record per
caso, in ``LIMEN_REPORTS_DIR``.

Env knobs:

* ``LIMEN_FAILURE_DAL`` / ``LIMEN_FAILURE_AL`` (ISO): la finestra; default
  tutto il registro, e per le allerte gli ultimi 30 giorni;
* ``LIMEN_FAILURE_RADIUS_KM`` (10): il raggio dei vicini per l'errore di
  localizzazione;
* ``LIMEN_FAILURE_TOLERANCE_H`` (12): la tolleranza di ``anticipo.sql``;
* ``LIMEN_FAILURE_NEAR_MARGIN`` (0.05): «vicino alla soglia»;
* ``LIMEN_FAILURE_ALERTS`` (1): ``0`` salta le allerte senza evento.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from limen.cli import provenienza
from limen.core.failure_intelligence import (
    CAUSE_LABELS_IT,
    CLASS_ORDER,
    Cause,
    Diagnosis,
    DiagnosisParams,
    as_record,
    diagnose_alert,
    diagnose_event,
    tally,
    target_class,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.db import lifespan_pool
from limen.data.repos import failure_intelligence_repo as repo

log = get_logger(__name__)

REPORTS_DIR = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
_GIORNI_ALLERTE = 30
_ESEMPI = 3
_KIND_IT = {
    "missed": "eventi mancati",
    "hit": "eventi colti (anticipati o contemporanei)",
    "not_verifiable": "eventi non verificabili",
    "alert_without_event": "allerte senza evento noto (comune-giorno)",
}


def _parse_dt(env_name: str) -> datetime | None:
    raw = os.getenv(env_name, "").strip()
    if not raw:
        return None
    parsed = datetime.fromisoformat(raw)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _f(x: float | None, nd: int = 3) -> str:
    return "—" if x is None else f"{x:.{nd}f}"


def _neighbour_flag(target: str | None, cls: str) -> bool:
    return target is not None and CLASS_ORDER.index(cls) >= CLASS_ORDER.index(target)


def _counts_table(diagnoses: Sequence[Diagnosis], kind: str) -> list[str]:
    sel = [d for d in diagnoses if d.kind == kind]
    if not sel:
        return ["Nessun caso.", ""]
    hazards = [h for h in HazardType if any(d.hazard is h for d in sel)]
    counts = tally(sel)
    causes = [c for c in Cause if any(d.cause is c for d in sel)]
    lines = [
        "| Causa | " + " | ".join(h.value for h in hazards) + " | Totale |",
        "|---|" + "---|" * (len(hazards) + 1),
    ]
    for c in causes:
        row = [counts[(kind, h.value, c.value)] for h in hazards]
        lines.append(
            f"| `{c.value}` — {CAUSE_LABELS_IT[c]} | "
            + " | ".join(str(n) for n in row)
            + f" | **{sum(row)}** |"
        )
    tot = [sum(d.hazard is h for d in sel) for h in hazards]
    lines.append("| **Totale** | " + " | ".join(str(n) for n in tot) + f" | **{len(sel)}** |")
    return [*lines, ""]


def _flag_line(sel: Sequence[Diagnosis]) -> str:
    flags = Counter(f for d in sel for f in d.flags)
    if not flags:
        return "Flag: nessuno."
    return "Flag: " + ", ".join(f"`{k}` {v}" for k, v in sorted(flags.items()))


def _event_table(sel: Sequence[Diagnosis]) -> list[str]:
    lines = [
        "| Evento | Fondo | Prevista max | Serviva | Causa | Scarto | Innesco (serviva) "
        "| Predisp. | Fonte | Flag |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for d in sel:
        ev = d.evidence
        dec = ev.decomposition if ev is not None else None
        innesco = (
            "—" if dec is None else f"{dec.trigger_name} {_f(dec.trigger)} ({_f(d.trigger_needed)})"
        )
        lines.append(
            f"| {d.case} | {d.background or '—'} | {d.forecast_max or '—'} | {d.target or '—'} "
            f"| `{d.cause.value}` | {_f(d.gap)} | {innesco} "
            f"| {_f(dec.predisposition) if dec else '—'} | {ev.source if ev else '—'} "
            f"| {', '.join(d.flags) or '—'} |"
        )
    return [*lines, ""]


def _alert_section(sel: Sequence[Diagnosis]) -> list[str]:
    lines: list[str] = []
    for h in HazardType:
        mine = [d for d in sel if d.hazard is h]
        if not mine:
            continue
        rami = Counter(
            d.evidence.decomposition.trigger_name
            for d in mine
            if d.evidence is not None and d.evidence.decomposition is not None
        )
        lines += [
            f"### {h.value}",
            "",
            f"{len(mine)} comuni-giorno. Ramo dell'innesco: "
            + (", ".join(f"{k} {v}" for k, v in sorted(rami.items())) or "—")
            + ". "
            + _flag_line(mine),
            "",
        ]
        for c in Cause:
            ex = [d for d in mine if d.cause is c][:_ESEMPI]
            for d in ex:
                lines.append(f"- `{c.value}` · {d.case} ({d.place or '—'}): {d.note}")
        lines.append("")
    return lines


def write_report(
    diagnoses: Sequence[Diagnosis],
    *,
    dal: datetime | None,
    al: datetime | None,
    alerts_from: datetime | None,
    params: DiagnosisParams,
    radius_km: float,
) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    oggi = datetime.now(UTC).date()
    out = REPORTS_DIR / f"failure_report_{oggi}.md"
    dossier = REPORTS_DIR / f"failure_report_{oggi}.json"
    finestra = f"{dal.date() if dal else 'inizio'} → {al.date() if al else 'oggi'}"
    lines = [
        "# Failure intelligence — perché un evento è stato mancato (#832)",
        "",
        f"Registro delle verifiche: **{finestra}**"
        + (
            f" · allerte dal {alerts_from.date()} al {(al or datetime.now(UTC)).date()}"
            if alerts_from
            else ""
        ),
        "",
        "Diagnosi deterministica dal breakdown salvato, nessun LLM. "
        f"Margine «vicino alla soglia» {params.near_margin}, quota del terreno "
        f"maggioritaria {params.static_share_majority}, tolleranza di ricostruzione "
        f"{params.reconstruction_tolerance}, raggio dei vicini {radius_km:g} km.",
        "",
    ]
    for kind in ("missed", "not_verifiable", "hit", "alert_without_event"):
        sel = [d for d in diagnoses if d.kind == kind]
        lines += [f"## {_KIND_IT[kind].capitalize()}", "", *_counts_table(diagnoses, kind)]
        if not sel:
            continue
        if kind == "alert_without_event":
            lines += _alert_section(sel)
        elif kind != "not_verifiable":
            lines += [_flag_line(sel), "", *_event_table(sel)]
    provenienza.scrivi_report(out, "\n".join(lines))
    dossier.write_text(
        json.dumps([as_record(d) for d in diagnoses], ensure_ascii=False, indent=1, default=str)
        + "\n",
        encoding="utf-8",
    )
    return out


async def run() -> int:
    dal = _parse_dt("LIMEN_FAILURE_DAL")
    al = _parse_dt("LIMEN_FAILURE_AL")
    radius_km = float(os.getenv("LIMEN_FAILURE_RADIUS_KM", "10"))
    tolerance_h = int(os.getenv("LIMEN_FAILURE_TOLERANCE_H", "12"))
    params = DiagnosisParams(
        near_margin=float(
            os.getenv("LIMEN_FAILURE_NEAR_MARGIN", str(DiagnosisParams().near_margin))
        )
    )
    with_alerts = os.getenv("LIMEN_FAILURE_ALERTS", "1").strip() != "0"
    thresholds = {h: load_hazard_thresholds(h) for h in HazardType}
    fine = al or datetime.now(UTC)
    alerts_from = (dal or fine - timedelta(days=_GIORNI_ALLERTE)) if with_alerts else None

    async with lifespan_pool():
        events = await repo.verified_events(dal=dal, al=al)
        missed = [e.slug for e in events if e.esito == "mancata"]
        vicini = await repo.neighbour_peaks(missed, radius_km=radius_km, tolerance_h=tolerance_h)
        alerts = (
            await repo.alerts_without_event(dal=alerts_from, al=fine)
            if alerts_from is not None
            else []
        )

    diagnoses: list[Diagnosis] = []
    for e in events:
        extra: list[str] = []
        v = vicini.get(e.slug)
        if v is not None and _neighbour_flag(target_class(e.misura.get("fondo_classe_max")), v.cls):
            extra.append("neighbour_above")
        diagnoses.append(
            diagnose_event(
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
            )
        )
    for a in alerts:
        diagnoses.append(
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
            )
        )
    if not diagnoses:
        log.warning("failure_report.vuoto", dal=dal, al=al)
        return 0
    path = write_report(
        diagnoses, dal=dal, al=al, alerts_from=alerts_from, params=params, radius_km=radius_km
    )
    for (kind, hazard, cause), n in sorted(tally(diagnoses).items()):
        log.info("failure_report.cause", kind=kind, hazard=hazard, cause=cause, n=n)
    log.info("failure_report.done", report=str(path), casi=len(diagnoses))
    return 0
