"""Il laboratorio visto da fuori (#879): coda, salute, planner del giorno. Puro.

Le righe arrivano grezze dai repo (``esperimenti_repo.osservabilita``,
``attivita``, le sessioni e le proposte del planner); qui prendono la forma che
la pagina ``#/laboratorio/stato`` e ``GET /api/lab/stato`` mostrano. Niente si
ricalcola dai report: durate, risorse e impronte sono quelle registrate, e
quello che manca resta ``None`` («non registrato»), mai zero.

Gli allarmi sono codici con i loro numeri, non frasi: le parole sono della
pagina, in italiano e in inglese.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from limen.core.lab_broker import PlannerPolicy

#: Un errore di corsa mostrato in coda; il testo intero è nel dettaglio.
_ERRORE_MAX = 500
#: L'ipotesi di una proposta, accorciata: la sintesi, non il ragionamento.
_IPOTESI_MAX = 300


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v is not None else None


def _secondi(da: datetime | None, a: datetime | None) -> float | None:
    if da is None or a is None:
        return None
    return max((a - da).total_seconds(), 0.0)


def _quota(avanzamento: Mapping[str, Any] | None) -> float | None:
    if not avanzamento:
        return None
    tot, fatte = avanzamento.get("ore_totali"), avanzamento.get("ore_fatte")
    if not tot or fatte is None:
        return None
    return float(min(1.0, max(0.0, float(fatte) / float(tot))))


def corsa(
    r: Mapping[str, Any], *, adesso: datetime, durata_massima_ore: float, lease_secondi: float
) -> dict[str, Any]:
    """Una corsa della coda: avanzamento, tentativo, durata, risorse, impronta."""
    stato = r["stato"]
    in_corso = stato == "in_corso"
    fine = adesso if in_corso else r["finito_at"]
    durata = _secondi(r["iniziato_at"], fine) if stato != "in_coda" else None
    battito = _secondi(r["battito_at"], adesso) if in_corso else None
    errore = r["errore"]
    return {
        "id": r["id"],
        "name": r["nome"],
        "issue": r["issue"],
        "hazard": r["hazard_type"],
        "command": r["comando"],
        "state": stato,
        "priority": r["priorita"],
        "attempt": r["tentativo"],
        "runner": r["runner"],
        "queued_at": _iso(r["in_coda_da"] or r["creato_at"]),
        "started_at": _iso(r["iniziato_at"]),
        "finished_at": _iso(r["finito_at"]),
        "heartbeat_at": _iso(r["battito_at"]),
        "waiting_s": _secondi(r["in_coda_da"] or r["creato_at"], adesso)
        if stato == "in_coda"
        else None,
        "duration_s": durata,
        "heartbeat_age_s": battito,
        "progress": _quota(r["avanzamento"]),
        "stage": (r["avanzamento"] or {}).get("fase"),
        "requires": list(r["dipende_da"]),
        # Il tentativo dice con che codice e dati è davvero partita; la riga,
        # se non è ancora partita, con quali è stata messa in coda.
        "fingerprint": r["t_fingerprint"] or r["fingerprint"],
        "identity": r["identita"],
        "resources": r["t_risorse"],
        "exit_code": r["t_codice_uscita"],
        "error": errore[:_ERRORE_MAX] if errore else None,
        "over_timeout": bool(
            in_corso and durata is not None and durata > durata_massima_ore * 3600
        ),
        "stale_heartbeat": bool(in_corso and (battito is None or battito > lease_secondi)),
    }


def salute(
    attivita: Mapping[str, Any],
    corse: Sequence[Mapping[str, Any]],
    *,
    adesso: datetime,
    lease_secondi: float,
    durata_massima_ore: float,
) -> dict[str, Any]:
    """L'ultimo segno di vita e gli allarmi: corsa oltre il tempo, battito fermo, coda ferma.

    ``state`` è ``ok``, ``alert`` o ``unknown`` (il laboratorio non ha mai
    corso: niente da dire, non «tutto bene»)."""
    segni = [attivita.get(k) for k in ("ultimo_battito", "ultimo_inizio", "ultima_fine")]
    ultimo = max((s for s in segni if s is not None), default=None)
    allarmi: list[dict[str, Any]] = []
    for c in corse:
        if c["over_timeout"]:
            allarmi.append(
                {
                    "code": "over_timeout",
                    "run": c["id"],
                    "name": c["name"],
                    "seconds": c["duration_s"],
                    "limit_s": durata_massima_ore * 3600,
                }
            )
        if c["stale_heartbeat"]:
            allarmi.append(
                {
                    "code": "stale_heartbeat",
                    "run": c["id"],
                    "name": c["name"],
                    "seconds": c["heartbeat_age_s"],
                    "limit_s": lease_secondi,
                }
            )
    in_coda, in_corso = int(attivita.get("in_coda") or 0), int(attivita.get("in_corso") or 0)
    ferma = _secondi(ultimo, adesso)
    if in_coda and not in_corso and (ferma is None or ferma > lease_secondi):
        allarmi.append(
            {"code": "queue_idle", "queued": in_coda, "seconds": ferma, "limit_s": lease_secondi}
        )
    if allarmi:
        stato = "alert"
    elif ultimo is None:
        stato = "unknown"
    else:
        stato = "ok"
    return {
        "state": stato,
        "last_heartbeat_at": _iso(attivita.get("ultimo_battito")),
        "last_started_at": _iso(attivita.get("ultimo_inizio")),
        "last_finished_at": _iso(attivita.get("ultima_fine")),
        "last_activity_at": _iso(ultimo),
        "idle_s": ferma,
        "running": in_corso,
        "queued": in_coda,
        "failed_24h": int(attivita.get("falliti_24h") or 0),
        "lease_s": lease_secondi,
        "timeout_s": durata_massima_ore * 3600,
        "alerts": allarmi,
    }


def inizio_giorno(adesso: datetime) -> datetime:
    """La mezzanotte UTC di oggi: i tetti del planner sono per giorno UTC."""
    a = adesso.astimezone(UTC)
    return datetime(a.year, a.month, a.day, tzinfo=UTC)


def _proponente(modello: str | None) -> str:
    return "baseline" if (modello or "") == "baseline" else "model"


def _conti(registrate: int, accettate: int, p: PlannerPolicy) -> dict[str, int]:
    return {
        "proposed": registrate,
        "proposed_cap": p.max_proposals_per_day,
        "proposals_left": max(p.max_proposals_per_day - registrate, 0),
        "enqueued": accettate,
        "enqueued_cap": p.max_enqueued_per_day,
        # Un tetto solo per le messe in coda automatiche: planner e decisore AI.
        "enqueue_left": max(p.max_enqueued_per_day - accettate, 0),
    }


def _motivi_sessione(s: Mapping[str, Any]) -> list[str]:
    """Perché una sessione non ha portato tutto in coda: errori e conti del broker."""
    motivi = [str(e) for e in s["errors"]]
    if s["over_cap"]:
        motivi.append(f"over_cap:{s['over_cap']}")
    if s["duplicates"]:
        motivi.append(f"duplicates:{s['duplicates']}")
    if s["rejected"]:
        motivi.append(f"rejected:{s['rejected']}")
    return motivi


def planner(
    p: PlannerPolicy,
    *,
    oggi_model: tuple[int, int],
    oggi_baseline: tuple[int, int],
    sessioni: Sequence[Mapping[str, Any]],
    proposte: Sequence[Any],
    enqueue_auto: bool,
    adesso: datetime,
) -> dict[str, Any]:
    """Il planner di oggi contro i tetti di ``config/lab_planner.yaml``.

    La baseline senza AI non mette mai in coda da sola: il suo tetto di coda
    vale solo per le accettazioni a mano."""
    return {
        "day": inizio_giorno(adesso).date().isoformat(),
        "mode": "enqueue" if enqueue_auto else "propose_only",
        "caps": {
            "max_proposals_per_day": p.max_proposals_per_day,
            "max_enqueued_per_day": p.max_enqueued_per_day,
        },
        "budget": {"model": _conti(*oggi_model, p), "baseline": _conti(*oggi_baseline, p)},
        "sessions": [
            {
                "id": s["id"],
                "hazard": s["hazard"],
                "proposer": s["proposer"],
                "model": s["model"],
                "outcome": s["outcome"],
                "requests": s["requests"],
                "registered": s["registered"],
                "enqueued": s["enqueued"],
                "reasons": _motivi_sessione(s),
                "recorded_at": _iso(s["recorded_at"]),
            }
            for s in sessioni
        ],
        "proposals": [
            {
                "id": pr.id,
                "hazard": pr.hazard,
                "name": pr.nome,
                "command": pr.comando,
                "state": pr.stato,
                "source": pr.modello,
                "proposer": _proponente(pr.modello),
                "hypothesis": str(pr.ipotesi.get("statement", ""))[:_IPOTESI_MAX] or None,
                "evidence": list(pr.prove),
                "reasons": list(pr.motivi),
                "experiment_id": pr.esperimento_id,
                "decided_by": pr.deciso_da,
                "decided_at": _iso(pr.deciso_at),
                "created_at": _iso(pr.creata_at),
            }
            for pr in proposte
        ],
    }


__all__ = ["corsa", "inizio_giorno", "planner", "salute"]
