"""``limen active-health`` — la conferma della regola attiva dopo l'attivazione (#884).

Una versione attiva cambia l'allerta pubblica per comune. Nei giorni dopo
l'attivazione questo comando la misura sui giorni che essa stessa ha
pubblicato (le righe di ``comune_alerts`` con la sua ``params_version_id``,
orizzonte 0), contro la regola precedente applicata in ombra sugli stessi
valori grezzi, e la toglie da sola se è peggiore: carico oltre il tetto, o
recall con anticipo sotto la precedente di più del margine, quest'ultima solo
con campione sufficiente (``parameter_promotion.rollback_reasons``).

Il rollback gira anche con ``LAB__APPLY=false``: tornare indietro è la
direzione prudente. Passa dal compare-and-swap di ``lab_parameters_repo`` e
resta nell'audit (``lab:active-health``) con i motivi.

Variabili:

* ``LIMEN_ACTIVE_HEALTH_HAZARD`` — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_TRUTH_INDEPENDENT_ONLY`` / ``LIMEN_TRUTH_MIN_QUALITY`` — la verità
  come nel benchmark (#874).

Senza versione attiva non fa niente ed esce 0. Nessun modello.
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from typing import Any

from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR, eventi_veri
from limen.core import benchmark as bm
from limen.core import parameter_promotion as pp
from limen.core import prospective_shadow as ps
from limen.core.catalogo_verita import configurazione
from limen.core.comune_alerts import AlertRuleParams, base_rule
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters, build_catalogue
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo, comune_alerts_repo
from limen.data.repos import lab_parameters_repo as params_repo

log = get_logger(__name__)

KIND = "alert_rule"
ACTOR = "lab:active-health"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


async def _previous_rule(
    active: params_repo.ParameterVersion, hazard: HazardType
) -> tuple[AlertRuleParams, int | None]:
    """La regola precedente: la versione da cui si è attivata, o la base dello YAML."""
    base = base_rule(hazard)
    if active.previous_id is None:
        return base, None
    previous = await params_repo.by_id(active.previous_id)
    if previous is None:
        return base, None
    return ps.rule_params(previous.params, base), previous.id


async def check_active(
    hazard: HazardType, *, truth_filters: TruthFilters | None = None
) -> tuple[list[str], dict[str, Any]]:
    """Misura la versione attiva; se non regge la toglie. Ritorna i motivi e la misura.

    Il pool deve essere aperto. Senza versione attiva, o senza giorni conclusi
    dopo l'attivazione, i motivi sono vuoti: non misurato non è «peggiore»."""
    active = await params_repo.active(hazard.value, KIND)
    if active is None or active.activated_at is None:
        return [], {"active": None, "note": "Nessuna versione attiva: niente da confermare."}
    first = bm.giorno_italiano(active.activated_at) + timedelta(days=1)
    end = comune_alerts_repo.rome_today()
    info: dict[str, Any] = {
        "active": active.id,
        "activated_at": active.activated_at.isoformat(),
        "from": first.isoformat(),
        "to": (end - timedelta(days=1)).isoformat(),
    }
    if first >= end:
        info["note"] = "Nessun giorno concluso dopo l'attivazione: niente da confermare."
        return [], info
    previous, previous_id = await _previous_rule(active, hazard)
    info["previous"] = {"version_id": previous_id, "params": previous.model_dump()}
    states = await comune_alerts_repo.version_states(hazard, active.id, first, end)
    # La storia della precedente più la finestra d'anticipo degli eventi.
    warmup = bm.protocollo().finestra_giorni + previous.window_days
    series = await comune_alerts_repo.day_series(hazard, first - timedelta(days=warmup), end)
    reading = await catalogo_verita_repo.leggi()
    catalogue = build_catalogue(
        reading.segnalazioni,
        configurazione(),
        truth_filters or TruthFilters.from_env(),
        corrections=reading.corrections,
    )
    events = eventi_veri(catalogue, hazard)
    health = ps.active_health(states, series, previous, events, first)
    info["health"] = {
        "events": health.events,
        "episodes": health.episodes,
        "lead_recall": health.lead_recall,
        "previous_lead_recall": health.previous_lead_recall,
        "load": health.load,
        "previous_load": health.previous_load,
        "days": health.days,
    }
    if health.days < pp.policy().rollback.min_days:
        info["note"] = (
            f"In osservazione: {health.days} giorni misurati su "
            f"{pp.policy().rollback.min_days} prima del controllo."
        )
    reasons = pp.rollback_reasons(health, pp.policy())
    info["reasons"] = reasons
    if not reasons:
        return [], info
    try:
        restored = await params_repo.rollback(
            hazard.value, KIND, reasons=reasons, actor=ACTOR, expected_active_id=active.id
        )
    except params_repo.ActiveVersionChangedError as exc:
        log.warning("active_health.changed", version=active.id, error=str(exc))
        info["note"] = f"Rollback non eseguito: {exc}"
        return [], info
    info["restored"] = restored
    log.warning(
        "active_health.rolled_back",
        version=active.id,
        hazard=hazard.value,
        reasons=reasons,
        restored=restored,
    )
    return reasons, info


def report_body(hazard: HazardType, info: dict[str, Any]) -> str:
    lines = [f"# Conferma della regola attiva · {hazard.value}", ""]
    if info.get("active") is None or "health" not in info:
        lines += [info.get("note", "Niente da confermare."), ""]
        return "\n".join(lines)
    h = info["health"]
    prev = info["previous"]["version_id"]
    prev_label = "base dello YAML" if prev is None else f"versione {prev}"
    lines += [
        f"Versione attiva {info['active']} (attivata {info['activated_at'][:10]}), "
        f"contro la precedente ({prev_label}). "
        f"Giorni misurati dal {info['from']} al {info['to']}, sulle righe che la versione ha "
        "pubblicato; la precedente è applicata in ombra sugli stessi comuni-giorno.",
        "",
        "| giorni | eventi | episodi | recall con anticipo | precedente | carico | precedente |",
        "|---|---|---|---|---|---|---|",
        f"| {h['days']} | {h['events']} | {h['episodes']} | {_pct(h['lead_recall'])} | "
        f"{_pct(h['previous_lead_recall'])} | {_pct(h['load'])} | {_pct(h['previous_load'])} |",
        "",
    ]
    if info.get("reasons") and "restored" in info:
        lines.append("**Rollback eseguito** (anche con `LAB__APPLY=false`):")
        lines += [f"- {r}" for r in info["reasons"]]
        lines.append(f"- torna attiva: {info['restored'] or 'nessuna (valori di oggi)'}")
    elif info.get("reasons"):
        lines.append("Rollback richiesto ma non eseguito:")
        lines += [f"- {r}" for r in info["reasons"]]
    else:
        lines.append("La versione attiva regge: nessun rollback.")
    if info.get("note"):
        lines += ["", info["note"]]
    lines.append("")
    return "\n".join(lines)


def _stamp(d: date) -> str:
    return d.strftime("%Y%m%d")


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_ACTIVE_HEALTH_HAZARD", "").strip() or "landslide")
    truth_filters = TruthFilters.from_env()
    async with lifespan_pool():
        reasons, info = await check_active(hazard, truth_filters=truth_filters)
    metrics: dict[str, Any] = {"hazard": hazard.value, **info}
    if info.get("active") is None:
        # Un report anche qui: il laboratorio conta come fallita una corsa senza
        # report, e «nessuna regola attiva» è un esito, non un errore.
        log.info("active_health.no_active", hazard=hazard.value)
        metrics["active"] = None
        body = (
            f"# Conferma della regola attiva · {hazard.value}\n\n"
            "Nessuna versione attiva: niente da confermare.\n"
        )
    else:
        body = report_body(hazard, info)
    if truth_filters.active:
        metrics["truth_filters"] = truth_filters.as_dict()
    name = f"active_health_{hazard.value}_{_stamp(comune_alerts_repo.rome_today())}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(REPORTS_DIR / f"{name}.md", body)
    log.info("active_health.done", report=str(report), rolled_back=bool(reasons))
    return 0


__all__ = ["check_active", "report_body", "run"]
