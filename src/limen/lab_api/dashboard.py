"""Le letture della dashboard ``#/lab``: AI programmata, consumi, planner,
territori, campione e sfidante, corse.

In sola lettura come il resto di ``lab_api``: la pagina mostra quello che i
job di `lab-agents` e il laboratorio hanno prodotto, e non chiama nessun
modello. Le decisioni restano dell'AI e dei comandi (`limen lab …`, MCP).

**I token sono pubblici, i dollari mai** (`.claude/rules/llm.md`): del tetto
mensile esce solo la quota usata, in percento; né la spesa né il tetto.
Anche gli errori passano dal filtro, perché ``BudgetSuperatoError`` scrive il
tetto nel suo messaggio.
"""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from limen.api.jobs.ids import JOB_LAB_AGENTS_HEARTBEAT
from limen.config.settings import get_settings
from limen.core import lab_maturity, lab_objectives, lab_review
from limen.core.lab import Corsa, cadence, next_due, programma
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import (
    esperimenti_repo,
    job_runs_repo,
    lab_campaigns_repo,
    lab_parameters_repo,
    lab_planner_sessions_repo,
    lab_proposte_repo,
    model_runs_repo,
    spesa_llm_repo,
    verifiche_eventi_repo,
)
from limen.lab_agents.schedule import ai_jobs as job_programmati

log = get_logger(__name__)

#: Un importo in dollari in un testo libero: «10 $», «$10», «1.5 USD».
_DOLLARI = re.compile(r"(\$\s*\d[\d.,]*|\d[\d.,]*\s*(\$|USD|usd|dollari))")


def public_text(text: str | None) -> str | None:
    """Un errore come si può mostrare: senza il tetto né alcun importo."""
    if text is None:
        return None
    return _DOLLARI.sub("[importo]", lab_planner_sessions_repo.public_error(text))


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v is not None else None


async def _ultima(job_id: str) -> job_runs_repo.JobRun | None:
    runs = await job_runs_repo.recent(job_id, limit=1)
    return runs[0] if runs else None


def _verdetto(metrics: dict[str, Any]) -> dict[str, Any]:
    """Il verdetto di un job che misura (la verifica degli agenti, limen-agents#24):
    il complessivo e quello di ogni cancello, con i motivi. Gli altri job non
    ne hanno: ``verdict`` è ``None``, mai un GO sottinteso."""
    gates = metrics.get("gates")
    return {
        "verdict": metrics.get("verdict"),
        "gates": [
            {
                "gate": g.get("gate"),
                "verdict": g.get("verdict"),
                "reasons": [public_text(str(r)) for r in g.get("reasons") or []],
            }
            for g in gates
            if isinstance(g, dict)
        ]
        if isinstance(gates, list)
        else [],
    }


async def ai_jobs(adesso: datetime | None = None) -> dict[str, Any]:
    """I job con un modello: cosa fanno, quando girano, com'è andata l'ultima volta.

    Gli orari vengono da :func:`limen.lab_agents.schedule.ai_jobs`, la stessa
    funzione con cui `lab-agents` registra i trigger. Il modello è quello che ha
    risposto nella finestra dell'ultima corsa, da ``spesa_llm``."""
    ora = adesso or datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for job in job_programmati(get_settings()):
        run = await _ultima(job.job_id)
        modello = None
        if run is not None:
            modello = await spesa_llm_repo.ultimo_modello(
                job.origins, run.started_at, run.finished_at or ora
            )
        prossima = job.next_run(ora, run.started_at if run else None)
        out.append(
            {
                "job_id": job.job_id,
                "description": job.description,
                "kind": job.kind,
                "interval_minutes": job.interval_minutes,
                "hour_utc": job.hour_utc,
                "minute": job.minute if job.hour_utc is not None else None,
                "weekday": job.weekday,
                "next_run_at": _iso(prossima),
                "overdue": prossima is not None and prossima < ora,
                "last_run": None
                if run is None
                else {
                    "started_at": _iso(run.started_at),
                    "finished_at": _iso(run.finished_at),
                    "status": run.status,
                    "duration_s": run.duration_s,
                    "error": public_text(run.error),
                    "model": modello,
                    **_verdetto(run.metrics),
                },
            }
        )
    battito = await job_runs_repo.latest_global(JOB_LAB_AGENTS_HEARTBEAT)
    return {
        "generated_at": ora.isoformat(),
        "service_heartbeat_at": _iso(battito.finished_at or battito.started_at)
        if battito
        else None,
        "jobs": out,
    }


def _consumi(righe: list[spesa_llm_repo.Consumo]) -> list[dict[str, Any]]:
    return [
        {
            "key": r.chiave,
            "calls": r.richieste,
            "input_tokens": r.input_tokens,
            "output_tokens": r.output_tokens,
        }
        for r in righe
    ]


def cap_share_percent(spesa: Decimal, tetto: Decimal) -> int | None:
    """La quota del tetto mensile usata, intera; ``None`` con il tetto a zero
    (ogni chiamata è già ferma: lo dice ``paused``)."""
    if tetto <= 0:
        return None
    return int((spesa * 100 / tetto).to_integral_value())


async def ai_usage(oggi: datetime | None = None) -> dict[str, Any]:
    """Chiamate e token del mese per ruolo e per modello, e la quota del tetto.

    Mai dollari: né la spesa né il tetto escono da qui, solo il percento. Con
    due tetti (Claude, OpenAI) la quota è quella del più consumato, e la pausa
    vale se uno dei due è raggiunto."""
    giorno = (oggi or datetime.now(UTC)).date()
    llm = get_settings().llm
    spesa = await spesa_llm_repo.spesa_per_fornitore(llm.openai_prezzi_usd_mtok)
    tetti = {
        "anthropic": llm.anthropic_budget_mensile_usd,
        "openai": llm.openai_budget_mensile_usd,
    }
    per_ruolo = await spesa_llm_repo.consumi_del_mese("origine")
    per_modello = await spesa_llm_repo.consumi_del_mese("modello")
    in_pausa = any(spesa[f] >= tetti[f] for f in tetti)
    quote = [q for f in tetti if (q := cap_share_percent(spesa[f], tetti[f])) is not None]
    return {
        "month": giorno.strftime("%Y-%m"),
        "cap_used_percent": max(quote, default=None),
        "paused": in_pausa,
        "resumes_on": spesa_llm_repo.primo_del_mese_prossimo(giorno).isoformat()
        if in_pausa
        else None,
        "calls": sum(r.richieste for r in per_modello),
        "input_tokens": sum(r.input_tokens for r in per_modello),
        "output_tokens": sum(r.output_tokens for r in per_modello),
        "by_role": _consumi(per_ruolo),
        "by_model": _consumi(per_modello),
    }


async def planner_sessions(limite: int = 20) -> list[dict[str, Any]]:
    """Le ultime sessioni del planner: esito, modello, conti, errori (già pubblici)."""
    return [
        {
            "id": s["id"],
            "hazard": s["hazard"],
            "proposer": s["proposer"],
            "model": s["model"],
            "outcome": s["outcome"],
            "mode": s["mode"],
            "requests": s["requests"],
            "registered": s["registered"],
            "enqueued": s["enqueued"],
            "rejected": s["rejected"],
            "duplicates": s["duplicates"],
            "over_cap": s["over_cap"],
            "errors": [public_text(str(e)) for e in s["errors"]],
            "recorded_at": _iso(s["recorded_at"]),
        }
        for s in await lab_planner_sessions_repo.recent(limite)
    ]


async def campaigns(limite: int = 20) -> list[dict[str, Any]]:
    """Le campagne a più fedeltà, dalla più recente, senza lo stato interno."""
    return [
        {
            "id": c.id,
            "hazard": c.hazard,
            "command": c.command,
            "knob": c.knob,
            "strategy": c.strategy,
            "status": c.status,
            "candidates": len(c.candidates),
            "selected": c.selected,
            "selected_on": c.selected_on,
            "spent_hours": c.spent_hours,
            "created_by": c.created_by,
            "created_at": _iso(c.created_at),
            "updated_at": _iso(c.updated_at),
        }
        for c in await lab_campaigns_repo.listing(limite)
    ]


async def overview() -> dict[str, Any]:
    """I numeri di testa e del ciclo: eventi, confrontati, proposte, corse, in produzione.

    Le decisioni dell'AI e la quota del tetto hanno le loro letture."""
    esiti = await verifiche_eventi_repo.count_by_esito()
    corse = await esperimenti_repo.conti()
    attive = [v for v in await lab_parameters_repo.versions(500) if v.status == "active"]
    totale = sum(esiti.values())
    return {
        "verified_events": totale,
        "compared_events": totale - esiti.get("non_verificabile", 0),
        "proposals": await lab_proposte_repo.conta(),
        "experiments_total": corse["total"],
        "experiments_month": corse["month"],
        "active_parameters": len(attive),
    }


def _mese(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m")


def _quote(s: lab_maturity.Score) -> dict[str, Any]:
    return {"events": s.events, "hit_rate": s.hit_rate, "base_rate": s.base_rate}


async def territory(hazard: HazardType) -> dict[str, Any]:
    """Per regione: eventi confrontati, quota presa entro la finestra, caso, maturità;
    e la curva per mese (cumulata) di quota presa e caso.

    Una regione senza eventi ha ``maturity`` ``None``: non ancora misurata, non 0."""
    cfg = lab_maturity.config()
    righe = await verifiche_eventi_repo.per_territorio_corrette(hazard)

    def esito(r: verifiche_eventi_repo.RigaTerritorio) -> lab_maturity.Outcome:
        return lab_maturity.Outcome(r.esito, r.anticipo_sopra_fondo_ore, r.fondo_classe_max)

    regioni: list[dict[str, Any]] = []
    for aoi_id, nome in await verifiche_eventi_repo.regioni():
        s = lab_maturity.score((esito(r) for r in righe if r.aoi_id == aoi_id), cfg)
        regioni.append(
            {"aoi_id": aoi_id, "name": nome, **_quote(s), "maturity": lab_maturity.level(s, cfg)}
        )
    curva: list[dict[str, Any]] = []
    for mese in sorted({_mese(r.evento_at) for r in righe}):
        s = lab_maturity.score((esito(r) for r in righe if _mese(r.evento_at) <= mese), cfg)
        if s.events:
            curva.append({"month": mese, **_quote(s)})
    return {
        "hazard": hazard.value,
        "hit_window_hours": cfg.hit_window_hours,
        "levels": [lv.model_dump() for lv in cfg.levels],
        "regions": regioni,
        "curve": curva,
    }


#: Da quanto indietro si cerca l'ultimo sfidante in ombra.
_SFIDANTE_GIORNI = 14


def _mlflow_run(versione: str) -> dict[str, Any] | None:
    """Tag e metriche del run MLflow di una versione dello sfidante; ``None`` se non c'è."""
    from mlflow.tracking import MlflowClient

    s = get_settings().scoring
    client = MlflowClient(tracking_uri=s.mlflow_tracking_uri)
    mv = client.get_model_version(s.mlflow_registered_model, versione)
    if mv.run_id is None:
        return None
    run = client.get_run(mv.run_id)
    return {"tags": dict(run.data.tags), "metrics": dict(run.data.metrics)}


def _bool_tag(tags: dict[str, str], nome: str) -> bool | None:
    v = tags.get(nome)
    return None if v is None else v == "True"


def gate_items(run: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Le voci del cancello di promozione dal run MLflow (#483); ``None`` = non misurato."""
    g = get_settings().scoring
    tags: dict[str, str] = (run or {}).get("tags", {})
    metrics: dict[str, float] = (run or {}).get("metrics", {})

    def soglia(nome: str, metrica: str, limite: float, maggiore: bool) -> dict[str, Any]:
        v = metrics.get(metrica)
        passed = None if v is None else (v >= limite if maggiore else v <= limite)
        return {"id": nome, "value": v, "threshold": limite, "passed": passed}

    return [
        {
            "id": "spatial_cv",
            "value": None,
            "threshold": None,
            "passed": _bool_tag(tags, "gate_validazione"),
        },
        soglia("backtest_hit_rate", "backtest_hit_rate", g.promotion_hit_rate_min, True),
        soglia("backtest_far", "backtest_far", g.promotion_far_max, False),
        soglia(
            "backtest_lead_hours", "backtest_anticipo_ore", g.promotion_lead_time_hours_min, True
        ),
    ]


async def champion(adesso: datetime | None = None) -> dict[str, Any]:
    """Per pericolo: lo sfidante ML in ombra (versione) e le voci del cancello.

    Il registro MLflow ha un modello solo, quello delle frane: per gli altri
    pericoli il cancello è «non misurato». Un registro che non risponde è un
    degrado, non un errore della pagina."""
    ora = adesso or datetime.now(UTC)
    registrato = get_settings().scoring.mlflow_registered_model
    out: list[dict[str, Any]] = []
    for h in HazardType:
        ultimo = await model_runs_repo.latest_challenger(
            h, since=ora - timedelta(days=_SFIDANTE_GIORNI)
        )
        run = None
        if ultimo is not None and h.value in registrato:
            try:
                run = await asyncio.to_thread(_mlflow_run, ultimo[0])
            except Exception as exc:
                log.warning("integration.degraded", source="mlflow", error=str(exc))
        out.append(
            {
                "hazard": h.value,
                "champion": "V1",
                "challenger_version": ultimo[0] if ultimo else None,
                "challenger_seen_at": _iso(ultimo[1]) if ultimo else None,
                "promoted": _bool_tag((run or {}).get("tags", {}), "promoted"),
                "gate": gate_items(run),
            }
        )
    return {"hazards": out}


async def ai_activity(giorni: int = 30) -> dict[str, Any]:
    """Token per giorno e per ruolo negli ultimi ``giorni``. Solo token, mai dollari."""
    return {
        "days": giorni,
        "rows": [
            {"day": g.isoformat(), "role": o, "tokens": t}
            for g, o, t in await spesa_llm_repo.token_giornalieri(giorni)
        ],
    }


async def timeline(giorni: int = 30) -> dict[str, Any]:
    """Le corse degli ultimi ``giorni``, per la striscia: inizio, fine, stato."""
    return {
        "days": giorni,
        "runs": [
            {
                "id": r["id"],
                "name": r["nome"],
                "issue": r["issue"],
                "hazard": r["hazard_type"],
                "command": r["comando"],
                "state": r["stato"],
                "created_at": _iso(r["creato_at"]),
                "started_at": _iso(r["iniziato_at"]),
                "finished_at": _iso(r["finito_at"]),
            }
            for r in await esperimenti_repo.timeline(giorni)
        ],
    }


def scheduled_entries() -> list[tuple[int, Corsa]]:
    """Le corse del programma che sono controlli programmati: `every`, `not_before` o `dopo`."""
    return [
        (issue.numero, c)
        for issue in programma().issue
        for c in issue.corse
        if c.every is not None or c.not_before is not None or c.dopo
    ]


def scheduled_check(
    issue: int, c: Corsa, last: dict[str, Any] | None, adesso: datetime
) -> dict[str, Any]:
    """Pure: una riga di «Controlli programmati», dalla corsa e dalla sua ultima esecuzione.

    ``last`` è la riga di ``esperimenti_repo.latest_by_names``. L'esito è quello
    scritto nelle metriche del report (``GO``, ``NO-GO``, ``inconclusive``);
    ``None`` se il comando non lo scrive."""
    due = next_due(c, None if last is None else str(last["nome"]), adesso)
    return {
        "name": c.nome,
        "issue": issue,
        "command": c.comando,
        "hazard": c.pericolo.value if c.pericolo else None,
        "cadence": cadence(c),
        "not_before": _iso(c.not_before),
        "prerequisites": list(c.dopo),
        "next_due": _iso(due),
        "overdue": due is not None and due < adesso,
        "last_run": None
        if last is None
        else {
            "id": last["id"],
            "name": last["nome"],
            "state": last["stato"],
            "finished_at": _iso(last["finito_at"]),
            "outcome": lab_review.check_outcome(last["outcome"]),
            "decision": last["decisione"],
        },
    }


async def scheduled_checks(adesso: datetime | None = None) -> dict[str, Any]:
    """I controlli programmati del laboratorio: cadenza, prossima scadenza, ultima corsa."""
    ora = adesso or datetime.now(UTC)
    voci = scheduled_entries()
    ultime = await esperimenti_repo.latest_by_names([c.nome for _, c in voci])
    return {
        "generated_at": ora.isoformat(),
        "checks": [scheduled_check(i, c, ultime.get(c.nome), ora) for i, c in voci],
    }


async def objectives(adesso: datetime | None = None) -> dict[str, Any]:
    """Gli obiettivi delle epiche e quanto manca, dalle corse finite (sola lettura).

    Per ogni tappa: soglia, ultimo valore ufficiale, migliore, distanza, stato e
    data della misura. ``null`` è non misurato, mai zero."""
    ora = adesso or datetime.now(UTC)
    voci, _ = await lab_objectives.load_progress(ora.date())
    return {"generated_at": ora.isoformat(), "objectives": [v.as_dict() for v in voci]}


__all__ = [
    "ai_activity",
    "ai_jobs",
    "ai_usage",
    "campaigns",
    "cap_share_percent",
    "champion",
    "gate_items",
    "objectives",
    "overview",
    "planner_sessions",
    "public_text",
    "scheduled_check",
    "scheduled_checks",
    "scheduled_entries",
    "territory",
    "timeline",
]
