"""``limen prospective-shadow`` — la prova prospettica in ombra delle proposte (#876).

Per ogni proposta aperta di regola d'allerta del pericolo misura, sul periodo
sigillato e solo dal giorno dopo la proposta, la regola proposta contro
quella di riferimento (la versione attiva, o la base dello YAML) sulla serie
di produzione: il valore grezzo comune-giorno osservato di ``comune_alerts``.
Gli eventi sono quelli del catalogo della verità, con i filtri
``LIMEN_TRUTH_*`` come il benchmark.

Variabili:

* ``LIMEN_PROSPECTIVE_HAZARD`` — ``landslide`` (default), ``flood``, ``wildfire``;
* ``LIMEN_TRUTH_INDEPENDENT_ONLY`` / ``LIMEN_TRUTH_MIN_QUALITY`` — la verità
  senza le fonti tarate, o sopra una qualità (#874); spente di default.

Legge in sola lettura e scrive solo ``lab_prospective_evidence`` (una riga per
proposta misurata), più il report e le metriche in ``LIMEN_REPORTS_DIR``.
Nessun modello: il numero deve essere lo stesso a ogni ripetizione. Non
attiva niente: a fine corsa il runner del laboratorio passa l'ultima
evidenza a ``parameter_promotion.decide`` (``lab_params``).
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any

from limen.cli import provenienza
from limen.cli.benchmark import REPORTS_DIR, eventi_veri
from limen.core import benchmark as bm
from limen.core import prospective_shadow as ps
from limen.core.active_rule import active_rule
from limen.core.catalogo_verita import configurazione
from limen.core.comune_alerts import AlertRuleParams, base_rule
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.truth_quality import TruthFilters, build_catalogue
from limen.data.db import lifespan_pool
from limen.data.repos import catalogo_verita_repo, comune_alerts_repo, lab_holdout_repo
from limen.data.repos import lab_parameters_repo as params_repo
from limen.data.repos import lab_prospective_repo as evidence_repo

log = get_logger(__name__)

KIND = "alert_rule"


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x:.1%}"


def _rule(r: AlertRuleParams) -> str:
    if r.aggregation == "day":
        body = "giorno"
    elif r.aggregation == "ewma":
        body = f"ewma (peso {r.decay:.2f})"
    else:
        body = f"{r.aggregation} su {r.window_days} giorni"
    return f"{body}, soglia {r.cutoff:.3f}"


def report_body(
    hazard: HazardType,
    reference: AlertRuleParams,
    reference_id: int | None,
    rows: list[dict[str, Any]],
    notes: list[str],
) -> str:
    ref = f"versione {reference_id}" if reference_id is not None else "base dello YAML"
    lines = [
        f"# Prova prospettica in ombra · {hazard.value}",
        "",
        f"Riferimento: {ref} ({_rule(reference)}). Serie: il valore grezzo comune-giorno "
        "osservato di `comune_alerts`, solo dal giorno dopo la proposta e dentro il periodo "
        "sigillato. Le due regole sono lette sugli stessi comuni-giorno.",
        "",
    ]
    if rows:
        lines += [
            "| versione | regola | dal | al | eventi | episodi | recall con anticipo |"
            " riferimento | carico | carico riferimento |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            lines.append(
                f"| {r['version_id']} | {r['rule']} | {r['measured_from'][:10]} | "
                f"{r['measured_to'][:10]} | {r['events']} | {r['episodes']} | "
                f"{_pct(r['lead_recall'])} | {_pct(r['reference_lead_recall'])} | "
                f"{_pct(r['load'])} | {_pct(r['reference_load'])} |"
            )
    lines += ["", *(f"- {n}" for n in notes)] if notes else []
    lines += [
        "",
        "Più proposte misurate sullo stesso periodo sigillato, e la stessa misurata ogni "
        "settimana, sono confronti multipli sugli stessi giorni: una vittoria isolata può "
        "essere fortuna. Per questo l'attivazione chiede anche il gate GO sul periodo di "
        "prova, un campione minimo di eventi ed episodi, e una modifica a settimana.",
        "",
        "La misura non attiva niente: decide la policy dei parametri (`decide`), con "
        "l'interruttore `LAB__APPLY` o l'approvazione dell'operatore.",
        "",
    ]
    return "\n".join(lines)


async def _measure(
    v: params_repo.ParameterVersion,
    hazard: HazardType,
    reference: AlertRuleParams,
    reference_id: int | None,
    events: list[bm.EventoVero],
    sealed: lab_holdout_repo.Holdout,
    end: date,
) -> dict[str, Any] | None:
    """Misura una proposta e scrive la sua evidenza; ``None`` se non ha giorni conclusi."""
    since = ps.measurement_start(v.created_at, sealed.starts_on)
    first = since.date()
    if first >= end:
        return None
    proposed = ps.rule_params(v.params, base_rule(hazard))
    # La storia della regola più la finestra d'anticipo degli eventi.
    warmup = bm.protocollo().finestra_giorni + max(proposed.window_days, reference.window_days)
    series = await comune_alerts_repo.day_series(hazard, first - timedelta(days=warmup), end)
    evidence = ps.evidence_for(series, proposed, reference, events, since)
    measured_to = datetime.combine(end, time.min, tzinfo=ps.ROME)
    await evidence_repo.insert(
        v.id,
        hazard.value,
        evidence,
        measured_to=measured_to,
        reference_version_id=reference_id,
    )
    return {
        "version_id": v.id,
        "rule": _rule(proposed),
        "params": proposed.model_dump(),
        "measured_from": since.isoformat(),
        "measured_to": measured_to.isoformat(),
        "events": evidence.events,
        "episodes": evidence.episodes,
        "lead_recall": evidence.lead_recall,
        "reference_lead_recall": evidence.reference_lead_recall,
        "load": evidence.load,
        "reference_load": evidence.reference_load,
    }


async def run() -> int:
    hazard = HazardType(os.getenv("LIMEN_PROSPECTIVE_HAZARD", "").strip() or "landslide")
    truth_filters = TruthFilters.from_env()
    today = comune_alerts_repo.rome_today()
    rows: list[dict[str, Any]] = []
    notes: list[str] = []
    async with lifespan_pool():
        holdouts = sorted(
            (h for h in await lab_holdout_repo.open_holdouts() if h.hazard_type == hazard.value),
            key=lambda h: h.starts_on,
        )
        proposals = await params_repo.proposed(hazard.value, KIND)
        reference, reference_id = await active_rule(hazard)
        if not holdouts:
            notes.append("Nessun periodo sigillato aperto per il pericolo: niente da misurare.")
        elif not proposals:
            notes.append("Nessuna proposta aperta: niente da misurare.")
        else:
            sealed = holdouts[0]
            end = today if sealed.ends_on is None else min(today, sealed.ends_on + timedelta(1))
            reading = await catalogo_verita_repo.leggi()
            catalogue = build_catalogue(
                reading.segnalazioni,
                configurazione(),
                truth_filters,
                corrections=reading.corrections,
            )
            events = eventi_veri(catalogue, hazard)
            for v in proposals:
                # Una proposta che non si legge (fuori schema) diventa una nota:
                # le altre si misurano lo stesso.
                try:
                    row = await _measure(v, hazard, reference, reference_id, events, sealed, end)
                except Exception as exc:
                    log.exception("prospective.version_failed", version=v.id)
                    notes.append(f"Versione {v.id}: non misurata ({type(exc).__name__}: {exc}).")
                    continue
                if row is None:
                    notes.append(f"Versione {v.id}: nessun giorno concluso dopo la proposta.")
                else:
                    rows.append(row)

    metrics: dict[str, Any] = {
        "hazard": hazard.value,
        "reference": {"version_id": reference_id, "params": reference.model_dump()},
        "versions": [r["version_id"] for r in rows],
        "evidence": rows,
        "notes": notes,
    }
    if truth_filters.active:
        metrics["truth_filters"] = truth_filters.as_dict()
    name = f"prospective_{hazard.value}_{_stamp(today)}"
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / f"{name}.metriche.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(
        REPORTS_DIR / f"{name}.md", report_body(hazard, reference, reference_id, rows, notes)
    )
    log.info("prospective.done", report=str(report), versions=metrics["versions"])
    return 0


def _stamp(d: date) -> str:
    return d.strftime("%Y%m%d")


__all__ = ["report_body", "run"]
