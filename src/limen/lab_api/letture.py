"""Le letture del laboratorio, una volta sola per REST e MCP."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from datetime import UTC, datetime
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


async def applicazioni() -> dict[str, Any]:
    """Il registro dei parametri del laboratorio e l'audit delle decisioni (#880).

    ``apply`` dice se il laboratorio può attivare da solo; spento, le decisioni
    nell'audit sono in prova (``dry_run``). Una versione attiva non cambia le
    allerte pubbliche."""
    from limen.config.settings import get_settings
    from limen.data.repos import lab_parameters_repo

    versions = await lab_parameters_repo.versions()
    return {
        "apply": get_settings().lab.apply,
        "applicazioni": [v.to_dict() for v in versions],
        "audit": await lab_parameters_repo.audit(),
        "nota": "una versione attiva la legge solo l'ombra del laboratorio: "
        "le allerte pubbliche non cambiano",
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

    Solo i campi pubblici: niente prove grezze, niente spesa."""
    from limen.data.repos import lab_ai_decisions_repo

    return await lab_ai_decisions_repo.recent(max(1, min(limit, AI_DECISIONS_MAX)))
