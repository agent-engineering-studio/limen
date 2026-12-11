"""Le letture del laboratorio, una volta sola per REST e MCP."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from importlib import resources
from typing import Any

import yaml

from limen.core.lab import programma as programma_lab
from limen.core.models.hazard import HazardType
from limen.data.repos import esperimenti_repo

#: I blocchi di uno YAML di pericolo che una calibrazione tocca: pesi, classi,
#: allerte, calibrazione. Il resto (costanti fisiche, tabelle) non si regola.
_BLOCCHI_CALIBRATI = ("weights", "classes", "alerts", "pc_alert", "calibration", "cancello_innesco")


async def esperimenti(limite: int = 200, scarto: int = 0) -> list[dict[str, Any]]:
    """Gli esperimenti senza il testo dei report: in corso, in coda, finiti."""
    return [asdict(e) for e in await esperimenti_repo.lista(limite, scarto)]


async def esperimento(esperimento_id: int) -> dict[str, Any] | None:
    """Un esperimento con il suo report; ``None`` se non esiste."""
    e = await esperimenti_repo.dettaglio(esperimento_id)
    return None if e is None else asdict(e)


async def tentativi(esperimento_id: int) -> list[dict[str, Any]] | None:
    """Le corse di un esperimento, dalla più recente; ``None`` se non esiste."""
    if await esperimenti_repo.dettaglio(esperimento_id) is None:
        return None
    return [asdict(t) for t in await esperimenti_repo.tentativi(esperimento_id)]


def programma() -> dict[str, Any]:
    """Le issue di misura e le loro corse, o perché oggi non ne hanno."""
    return programma_lab().model_dump(mode="json")


async def benchmark(limite: int = 50) -> list[dict[str, Any]]:
    """I benchmark champion-challenger (#826), dal più recente, con le metriche.

    Un benchmark non finito ha ``metriche`` ``None``: non misurato, non zero."""
    righe = [e for e in await esperimenti_repo.lista(500, 0) if e.comando == "benchmark"]
    return [
        {
            "id": e.id,
            "nome": e.nome,
            "pericolo": e.hazard_type,
            "stato": e.stato,
            "finito_at": e.finito_at,
            "decisione": e.decisione,
            "metriche": e.metriche,
        }
        for e in righe[:limite]
    ]


def calibrazioni() -> dict[str, Any]:
    """I numeri regolabili in vigore per pericolo, con l'impronta del loro YAML.

    Sono quelli che una calibrazione può cambiare (pesi, classi, allerte,
    cancelli); l'impronta dice se due misure hanno visto gli stessi."""
    out: dict[str, Any] = {}
    for h in HazardType:
        try:
            testo = (
                resources.files("limen.config")
                .joinpath(f"hazards/{h.value}.yaml")
                .read_text("utf-8")
            )
        except FileNotFoundError:
            continue
        dati = yaml.safe_load(testo) or {}
        out[h.value] = {
            "model_version": dati.get("model_version"),
            "sha256_yaml": hashlib.sha256(testo.encode("utf-8")).hexdigest(),
            "parametri": {k: dati[k] for k in _BLOCCHI_CALIBRATI if k in dati},
        }
    return out


#: Cosa cambia davvero una versione attiva di ``alert_rule``: la legge
#: l'allerta per comune (``comune_alerts``), che è pubblica solo con
#: ``ALERT__LEVEL=comune`` (#884, #1020).
NOTA_APPLICAZIONI = {
    "comune": "una versione attiva cambia l'allerta pubblica per comune",
    "cell": "una versione attiva cambia l'allerta per comune, che oggi non è "
    "quella pubblica: le allerte pubbliche partono per cella e non cambiano",
}


async def applicazioni() -> dict[str, Any]:
    """Il registro dei parametri del laboratorio e l'audit delle decisioni (#880).

    ``apply`` dice se il laboratorio può attivare da solo; spento, le decisioni
    nell'audit sono in prova (``dry_run``). ``nota`` dice, secondo
    ``ALERT__LEVEL``, se una versione attiva cambia le allerte pubbliche."""
    from limen.config.settings import get_settings
    from limen.data.repos import lab_parameters_repo

    settings = get_settings()
    versions = await lab_parameters_repo.versions()
    return {
        "apply": settings.lab.apply,
        "alert_level": settings.alert.level,
        "applicazioni": [v.to_dict() for v in versions],
        "audit": await lab_parameters_repo.audit(),
        "nota": NOTA_APPLICAZIONI[settings.alert.level],
    }


#: Le corse fallite che la coda mostra ancora: un giorno, poi stanno nella storia.
FALLITI_ORE = 24.0
#: Al più tante righe nella vista della coda.
CODA_MAX = 100


async def stato(adesso: datetime | None = None) -> dict[str, Any]:
    """La coda, la salute del laboratorio e il planner di oggi (#879)."""
    from limen.config.settings import get_settings
    from limen.core import lab_broker, lab_control
    from limen.core import lab_osservabilita as oss
    from limen.data.repos import lab_planner_sessions_repo, lab_proposte_repo

    ora = adesso or datetime.now(UTC)
    cfg = get_settings().lab
    righe = await esperimenti_repo.osservabilita(falliti_ore=FALLITI_ORE, limite=CODA_MAX)
    corse = [
        oss.corsa(
            r,
            adesso=ora,
            durata_massima_ore=cfg.durata_massima_ore,
            lease_secondi=cfg.lease_secondi,
        )
        for r in righe
    ]
    inizio = oss.inizio_giorno(ora)
    return {
        "generated_at": ora.isoformat(),
        "control": await lab_control.state(),
        "health": oss.salute(
            await esperimenti_repo.attivita(),
            corse,
            adesso=ora,
            lease_secondi=cfg.lease_secondi,
            durata_massima_ore=cfg.durata_massima_ore,
        ),
        "runs": corse,
        "planner": oss.planner(
            lab_broker.policy(),
            oggi_model=await lab_proposte_repo.oggi(baseline=False),
            oggi_baseline=await lab_proposte_repo.oggi(baseline=True),
            sessioni=await lab_planner_sessions_repo.since(inizio),
            proposte=await lab_proposte_repo.dal(inizio),
            enqueue_auto=cfg.planner_enqueue,
            adesso=ora,
        ),
    }


async def storia(*, issue: int | None = None, impronta: str | None = None) -> list[dict[str, Any]]:
    """La memoria del laboratorio per un'issue o un'impronta: `limen lab history` (#871)."""
    return await esperimenti_repo.history(issue=issue, key=impronta)


#: Al più tante decisioni del decisore AI in una lettura.
AI_DECISIONS_MAX = 200


async def ai_decisions(limit: int = 50) -> list[dict[str, Any]]:
    """Le ultime decisioni del decisore AI, con il perché e l'esito (migrazione 131).

    Solo i campi pubblici: niente prove grezze, niente spesa. ``summary`` è la
    proiezione per la vista «Oggi» (#993): i numeri «prima e dopo» da chiavi
    note, i controlli noti, la confidenza in tre livelli."""
    from limen.core import lab_decider, lab_today
    from limen.data.repos import lab_ai_decisions_repo

    min_confidence = lab_decider.config().min_confidence
    rows = await lab_ai_decisions_repo.recent(max(1, min(limit, AI_DECISIONS_MAX)), evidence=True)
    out: list[dict[str, Any]] = []
    for r in rows:
        evidence = r.pop("evidence")
        r["summary"] = lab_today.decision_summary(
            r["subject_kind"], evidence, r["confidence"], min_confidence
        )
        out.append(r)
    return out


#: I mesi della serie «come sono andate le allerte».
TODAY_MONTHS = 12
#: Le corse finite su cui si stima la durata di una prova.
TRIALS_HISTORY_DAYS = 60


#: Il catalogo della verità costa ~10 s a lettura e cambia al più una volta al
#: giorno: la vista «Oggi», che si rinfresca ogni 30 s, lo rilegge ogni ora.
CATALOGUE_TTL = timedelta(hours=1)
_catalogue: tuple[datetime, dict[HazardType, list[tuple[str, datetime]]]] | None = None
_catalogue_lock = asyncio.Lock()


async def _catalogue_events(ora: datetime) -> dict[HazardType, list[tuple[str, datetime]]]:
    """Gli eventi del catalogo della verità per pericolo (comune, istante), con
    le correzioni applicate: gli stessi che usa ``active-health`` (#1020)."""
    global _catalogue
    async with _catalogue_lock:
        if _catalogue is None or ora - _catalogue[0] > CATALOGUE_TTL:
            from limen.core.catalogo_verita import configurazione
            from limen.core.truth_quality import TruthFilters, build_catalogue
            from limen.data.repos import catalogo_verita_repo

            reading = await catalogo_verita_repo.leggi()
            events: dict[HazardType, list[tuple[str, datetime]]] = {}
            for e in build_catalogue(
                reading.segnalazioni,
                configurazione(),
                TruthFilters.from_env(),
                corrections=reading.corrections,
            ):
                events.setdefault(e.hazard, []).append((e.istat, e.quando))
            _catalogue = (ora, events)
        return _catalogue[1]


async def today(adesso: datetime | None = None) -> dict[str, Any]:
    """La vista «Oggi» (#993): per pericolo la regola in servizio e i conti,
    i passaggi di una modifica, la serie mensile degli eventi avvisati in anticipo.

    Nessun parametro, nessun testo libero: solo stati e conteggi.

    La serie mensile legge ``verifiche_eventi`` attraverso ``event_corrections``,
    come ``/api/lab/territory``: un doppione esce, una verifica con data o
    comuni corretti resta fuori dal conto come non verificabile."""
    from limen.core import lab_maturity, lab_today
    from limen.core import parameter_promotion as pp
    from limen.data.repos import (
        comune_alerts_repo,
        lab_parameters_repo,
        lab_proposte_repo,
        verifiche_eventi_repo,
    )

    ora = adesso or datetime.now(UTC)
    hazards = [h.value for h in HazardType]
    versions = [v.to_dict() for v in await lab_parameters_repo.versions(500)]
    proposals = [
        {"hazard": p.hazard, "state": p.stato} for p in await lab_proposte_repo.lista(1000)
    ]
    from limen.config.settings import get_settings
    from limen.core import lab_osservabilita as oss

    lab_cfg = get_settings().lab
    runs = [
        {
            k: c[k]
            for k in ("id", "hazard", "command", "state", "progress", "queued_at", "started_at")
        }
        for c in (
            oss.corsa(
                r,
                adesso=ora,
                durata_massima_ore=lab_cfg.durata_massima_ore,
                lease_secondi=lab_cfg.lease_secondi,
            )
            for r in await esperimenti_repo.osservabilita(falliti_ore=0.0, limite=CODA_MAX)
        )
        if c["state"] in ("in_coda", "in_corso")
    ]
    cfg = lab_maturity.config()
    months = lab_today.last_months(ora, TODAY_MONTHS)
    since = date.fromisoformat(f"{months[0]}-01")
    monthly: dict[str, Any] = {}
    false_alarms: dict[str, Any] = {}
    for h in HazardType:
        righe = await verifiche_eventi_repo.per_territorio_corrette(h)
        first_day, days, measured = await comune_alerts_repo.alert_days(h, since)
        false_alarms[h.value] = {
            "since": first_day.isoformat() if first_day else None,
            "months": lab_today.false_alarms_monthly(
                days,
                measured,
                (await _catalogue_events(ora)).get(h, ()),
                months,
                now=ora,
                window_hours=cfg.hit_window_hours,
                lag_hours=cfg.verification_lag_hours,
            ),
        }
        monthly[h.value] = lab_today.monthly_hits(
            (
                (
                    r.evento_at,
                    lab_maturity.Outcome(r.esito, r.anticipo_sopra_fondo_ore, r.fondo_classe_max),
                )
                for r in righe
            ),
            months,
            cfg,
        )
    observation_days = pp.policy().rollback.min_days
    return {
        "generated_at": ora.isoformat(),
        "observation_days": observation_days,
        "hazards": lab_today.hazard_states(hazards, versions, proposals, runs),
        "pipeline": lab_today.pipeline(
            versions, proposals, runs, observation_days=observation_days, now=ora
        ),
        "runs": runs,
        "trials_end": lab_today.trials_end(
            runs, await esperimenti_repo.median_hours_by_command(TRIALS_HISTORY_DAYS), ora
        ),
        "hit_window_hours": cfg.hit_window_hours,
        "monthly": monthly,
        "false_alarms": false_alarms,
    }
