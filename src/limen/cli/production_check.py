"""``limen production-check`` — la produzione contro il cancello di #712 (#891).

In sola lettura, sui dati di produzione di una finestra:

* **presi**: comuni con un evento anticipato sopra lo sfondo entro 72 h, sui
  comuni con un evento verificabile (il registro di ``limen
  verifications-report``); gli eventi non verificabili a parte;
* **carico**: la quota di comuni-giorno ≥ Moderato, su tutti gli orizzonti e
  sul solo +24 h, con numeratore, denominatore e giorni (``carico.sql``).
  Le corse previsionali «cieche» (la pioggia neutra con ``measured`` NULL, la
  regola in ``config/lab_checks.yaml``) e quelle in
  ``LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS`` escono dal conto;
* **copertura**: primo e ultimo giorno, giorni valutati, giorni esclusi con
  il motivo;
* **esito**: GO, NO-GO o ``inconclusive`` contro il cancello di
  ``config/lab_checks.yaml``;
* **allerta per comune contro per cella** sugli ultimi giorni conclusi: solo
  una raccomandazione per ``ALERT__LEVEL``.

Non cambia soglie né impostazioni, non chiama modelli. Il GO / NO-GO lo
decide il decisore AI del laboratorio su questo report.

Variabili:

* ``LIMEN_PRODUCTION_CHECK_HAZARD`` — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_PRODUCTION_CHECK_FROM`` / ``_TO`` — ISO 8601 (default: gli ultimi
  ``default_days`` giorni civili interi fino alla mezzanotte di oggi);
* ``LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS`` — id di ``job_runs`` separati da virgola.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, date, datetime, timedelta
from typing import Any

from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR
from limen.core import lab_checks as lc
from limen.core import lab_evidence
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.db import lifespan_pool
from limen.data.repos import carico_repo, comune_alerts_repo
from limen.data.repos.carico_repo import Carico
from limen.data.repos.verifiche_eventi_repo import RigaVerifica, elenca

log = get_logger(__name__)


def _parse_dt(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def window_from_env(now: datetime, cfg: lc.ProductionCheck) -> tuple[datetime, datetime]:
    start_raw = os.getenv("LIMEN_PRODUCTION_CHECK_FROM", "").strip()
    end_raw = os.getenv("LIMEN_PRODUCTION_CHECK_TO", "").strip()
    default_start, default_end = lc.default_window(now, cfg.default_days)
    if not end_raw:
        end = default_end
        start = _parse_dt(start_raw) if start_raw else default_start
        return start, end
    end = _parse_dt(end_raw)
    start = _parse_dt(start_raw) if start_raw else end - timedelta(days=cfg.default_days)
    return start, end


def excluded_from_env() -> list[int]:
    raw = os.getenv("LIMEN_PRODUCTION_CHECK_EXCLUDE_RUNS", "")
    return sorted({int(p) for p in raw.split(",") if p.strip()})


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _share(num: int, den: int) -> float | None:
    return num / den if den else None


def coverage(
    days: list[date],
    carico: Carico | None,
    runs: list[lc.ForecastRun],
    excluded: dict[int, str],
) -> dict[str, Any]:
    """Pure: i giorni della finestra valutati e, per gli altri, il motivo."""
    valutati = set(carico.elenco_giorni) if carico else set()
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
        "first_day": carico.dal_giorno.isoformat() if carico and carico.giorni else None,
        "last_day": carico.al_giorno.isoformat() if carico and carico.giorni else None,
        "days_in_window": len(days),
        "days_evaluated": len(valutati & set(days)),
        "days_excluded": esclusi,
    }


def measure(
    *,
    hazard: HazardType,
    start: datetime,
    end: datetime,
    righe: list[RigaVerifica],
    carico: Carico | None,
    runs: list[lc.ForecastRun],
    excluded: dict[int, str],
    alert_load: dict[str, int] | None,
    cfg: lc.ProductionCheck,
    release: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pure: dai conti letti alle metriche del report, esito compreso.

    ``evidence`` è il contratto versionato di #978 (``core/lab_evidence.py``);
    i campi di prima restano per i lettori dei report vecchi."""
    comuni, non_verificabili = lc.comuni_outcomes(
        (
            (r.comuni or (r.slug,), r.esito, r.anticipo_sopra_fondo_ore)
            for r in righe
            if r.hazard is hazard
        ),
        cfg.hit_window_hours,
    )
    presi = sum(c.anticipated for c in comuni)
    load_all: dict[str, Any] = {
        "numerator": carico.comuni_giorno_sopra if carico else 0,
        "denominator": carico.comuni * carico.giorni if carico else 0,
        "days": carico.giorni if carico else 0,
    }
    load_24: dict[str, Any] = {
        "numerator": carico.comuni_giorno_sopra_24h if carico else 0,
        "denominator": carico.comuni * carico.giorni_24h if carico else 0,
        "days": carico.giorni_24h if carico else 0,
    }
    for x in (load_all, load_24):
        x["share"] = _share(x["numerator"], x["denominator"])
    gated = load_24 if cfg.gate.load_horizon == "plus24" else load_all
    verdict = lc.production_outcome(
        anticipated=presi,
        verifiable=len(comuni),
        load_numerator=gated["numerator"],
        load_denominator=gated["denominator"],
        load_days=gated["days"],
        cfg=cfg,
    )
    metrics: dict[str, Any] = {
        "hazard": hazard.value,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "outcome": verdict.outcome,
        "reasons": list(verdict.reasons),
        # `gate.outcome`: il gate che il decisore AI legge (`lab_review.declares_gate`).
        "gate": {
            **cfg.gate.model_dump(),
            "outcome": verdict.outcome,
            "reasons": list(verdict.reasons),
        },
        "anticipated": {
            "comuni_anticipated": presi,
            "comuni_verifiable": len(comuni),
            "share": _share(presi, len(comuni)),
            "events_unverifiable": non_verificabili,
            "hit_window_hours": cfg.hit_window_hours,
        },
        "load": {"all_horizons": load_all, "plus24": load_24},
        "coverage": coverage(lc.window_days(start, end), carico, runs, excluded),
        "runs": {
            "seen": len(runs),
            "excluded": [
                {"id": r.id, "started_at": r.started_at.isoformat(), "reason": excluded[r.id]}
                for r in runs
                if r.id in excluded
            ]
            + [
                {"id": i, "started_at": None, "reason": excluded[i]}
                for i in sorted(excluded)
                if i not in {r.id for r in runs}
            ],
        },
    }
    cov = metrics["coverage"]
    metrics["evidence"] = lab_evidence.evidence(
        check=f"production-check:{hazard.value}",
        window_from=start,
        window_to=end,
        civil_days="Europe/Rome",
        config=lab_evidence.config_version([lc.config_path()]),
        release=release or {},
        data={
            "events": "verifiche_eventi",
            "load": "risk_assessments (orizzonti +24/+48/+72 h, corse riuscite)",
            "model_versions": (release or {}).get("model_versions", {}),
        },
        counts={
            "comuni_anticipated": presi,
            "comuni_verifiable": len(comuni),
            "events_unverifiable": non_verificabili,
            "load_numerator": gated["numerator"],
            "load_denominator": gated["denominator"],
            "load_days": gated["days"],
            "load_horizon": cfg.gate.load_horizon,
        },
        coverage={k: cov[k] for k in ("first_day", "last_day", "days_in_window", "days_evaluated")},
        exclusions=[{"kind": "day", **d} for d in cov["days_excluded"]]
        + [{"kind": "forecast_run", **r} for r in metrics["runs"]["excluded"]],
        criteria=lc.production_criteria(
            anticipated=presi,
            verifiable=len(comuni),
            load_numerator=gated["numerator"],
            load_denominator=gated["denominator"],
            load_days=gated["days"],
            cfg=cfg,
        ),
    )
    if alert_load is not None:
        comune = _share(alert_load["comune_alerts"], alert_load["measured"])
        cella = _share(alert_load["cell_alerts"], alert_load["measured"])
        metrics["alert_level"] = {
            **alert_load,
            "comune_share": comune,
            "cell_share": cella,
            "recommendation": lc.alert_level_recommendation(comune, cfg.gate.max_load_share),
        }
    return metrics


_ESITO = {"GO": "**GO**", "NO-GO": "**NO-GO**", "inconclusive": "**inconcludente**"}


def report_body(m: dict[str, Any]) -> str:
    a, lo, cov = m["anticipated"], m["load"], m["coverage"]
    g = m["gate"]
    lines = [
        f"# Verifica di produzione · {m['hazard']}",
        "",
        f"Finestra {m['from']} → {m['to']} (giorni civili italiani). "
        "In sola lettura: nessuna soglia né impostazione cambia.",
        "",
        f"Esito contro il cancello di #712: {_ESITO[m['outcome']]}"
        + (f" — {'; '.join(m['reasons'])}" if m["reasons"] else ""),
        "",
        f"Cancello: presi ≥ {g['min_anticipated_share']:.0%} entro "
        f"{a['hit_window_hours']:g} h, carico ≤ {g['max_load_share']:.0%} "
        f"({'solo +24 h' if g['load_horizon'] == 'plus24' else 'tutti gli orizzonti'}).",
        "",
        "## Presi",
        "",
        f"- Comuni con un evento anticipato entro {a['hit_window_hours']:g} h: "
        f"**{a['comuni_anticipated']}** su {a['comuni_verifiable']} verificabili "
        f"({_pct(a['share'])})",
        f"- Eventi non verificabili, fuori dal conto: {a['events_unverifiable']}",
        "",
        "## Carico (comuni-giorno ≥ Moderato)",
        "",
        "| orizzonte | comuni-giorno sopra | comuni-giorno | giorni | quota |",
        "|---|---|---|---|---|",
    ]
    for nome, x in (("tutti", lo["all_horizons"]), ("+24 h", lo["plus24"])):
        lines.append(
            f"| {nome} | {x['numerator']} | {x['denominator']} | {x['days']} | {_pct(x['share'])} |"
        )
    lines += [
        "",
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
        lines += [
            f"## Allerta per comune o per cella (ultimi {al['days']} giorni misurati)",
            "",
            f"- Per comune: {al['comune_alerts']} comuni-giorno su {al['measured']} misurati "
            f"({_pct(al['comune_share'])})",
            f"- Per cella (spedite oggi, riportate al comune): {al['cell_alerts']} "
            f"({_pct(al['cell_share'])})",
            f"- Raccomandazione per `ALERT__LEVEL`: **{al['recommendation']}** "
            "(solo una raccomandazione: il cambio resta nel `.env` di produzione)",
            "",
        ]
    return "\n".join(lines)


def release() -> dict[str, Any]:
    """La release che ha misurato: versione, commit e ``model_version`` per pericolo."""
    p = provenienza.provenienza()
    return {"limen": p["limen"], "commit": p["commit"], "model_versions": p["versioni"]}


async def run() -> int:
    cfg = lc.config().production_check
    hazard = HazardType(os.getenv("LIMEN_PRODUCTION_CHECK_HAZARD", "").strip() or "landslide")
    now = datetime.now(UTC)
    start, end = window_from_env(now, cfg)
    manual = excluded_from_env()
    rule = cfg.outage.get(hazard.value)
    # L'ultimo istante prima della fine: i giorni civili sono quelli fino a lì.
    al = end - timedelta(microseconds=1)
    oggi = now.astimezone(lc.ROME).date()
    async with lifespan_pool():
        righe = await elenca(dal=start, al=end)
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
        for r in runs:
            if lc.is_outage(r, rule):
                excluded.setdefault(
                    r.id,
                    f"pioggia neutra e `measured` NULL su {r.neutral_rows} righe di {r.rows}",
                )
        carichi = await carico_repo.misura(dal=start, al=al, escluse=sorted(excluded))
        alert_load = await comune_alerts_repo.load_comparison(
            hazard, oggi - timedelta(days=cfg.alert_level_days), oggi
        )
    metrics = measure(
        hazard=hazard,
        start=start,
        end=end,
        righe=righe,
        carico=carichi.get(hazard),
        runs=runs,
        excluded=excluded,
        alert_load=alert_load,
        cfg=cfg,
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
        excluded_runs=len(excluded),
        report=str(report),
    )
    return 0


__all__ = [
    "coverage",
    "excluded_from_env",
    "measure",
    "release",
    "report_body",
    "run",
    "window_from_env",
]
