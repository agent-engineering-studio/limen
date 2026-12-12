"""Identificatori dei job periodici.

In un modulo a sé e non in `registration.py` per rompere un ciclo: la
registrazione importa i job, e un job che vuole tracciarsi (#75) ha bisogno
del proprio identificatore — importarlo da `registration` chiuderebbe
l'anello. `registration` li ri-esporta, così gli import esistenti non cambiano.
"""

from __future__ import annotations

JOB_HOURLY_MONITORING = "limen-hourly-monitoring"
JOB_FORECAST_MONITORING = "limen-forecast-monitoring"
JOB_FORECAST_HISTORY = "limen-forecast-history"
JOB_DAILY_REPORT = "limen-daily-report"
JOB_NOWCAST_MONITORING = "limen-nowcast-monitoring"
JOB_FIRMS_MONITORING = "limen-firms-monitoring"
JOB_ALERT_DIGEST = "limen-alert-digest"
JOB_CACHE_CLEANUP = "limen-cache-cleanup"
JOB_PARTITIONS = "limen-partitions"
JOB_IOT_ROLLUP = "limen-iot-rollup"
JOB_IOT_PARTITION_ROLLOVER = "limen-iot-partition-rollover"
JOB_DRIFT_MONITOR = "limen-drift-monitor"
JOB_HTML_REPORT = "limen-html-report"
JOB_BRIEFING_ENRICHMENT = "limen-briefing-enrichment"
JOB_NIGHTLY = "limen-nightly"
JOB_DPC_BOLLETTINI = "limen-dpc-bollettini"
JOB_INGV_SYNC = "limen-ingv-sync"
JOB_FEDELTA_RACCONTI = "limen-fedelta-racconti"
JOB_RACCOLTA_EVENTI = "limen-raccolta-eventi"
JOB_VERIFICA_EEA = "limen-verifica-eea"
#: Le serie temporali EGMS che mancano sul disco, una volta a settimana.
JOB_EGMS_SERIES = "limen-egms-series"
#: La qualità dei dati, già un passo della notte: ora un job del servizio `lab-agents`.
JOB_QUALITA_DATI = "limen-qualita-dati"
#: Una sessione al giorno del planner del laboratorio, dentro i tetti di `lab_planner.yaml`.
JOB_LAB_PLANNER = "limen-lab-planner"
#: Il decisore AI del laboratorio: decide dentro i gate e chiude gli esiti (migrazione 131).
JOB_LAB_DECIDER = "limen-lab-decider"
#: La verifica settimanale degli agenti su un modello vero (limen-agents#24): G2, G3, G4.
JOB_LIVE_EVAL = "limen-live-eval"
#: Il battito del servizio `lab-agents` (`limen lab agents`), separato da quello del worker.
JOB_LAB_AGENTS_HEARTBEAT = "limen-lab-agents-heartbeat"
#: Il battito del worker (`limen worker`): porta anche lo spazio su disco (#408).
JOB_WORKER_HEARTBEAT = "limen-worker-heartbeat"
#: Un buco fra due battiti, scritto al risveglio (#655).
JOB_WORKER_INTERRUZIONE = "limen-worker-interruzione"


__all__ = [
    "JOB_ALERT_DIGEST",
    "JOB_BRIEFING_ENRICHMENT",
    "JOB_CACHE_CLEANUP",
    "JOB_DAILY_REPORT",
    "JOB_DPC_BOLLETTINI",
    "JOB_DRIFT_MONITOR",
    "JOB_EGMS_SERIES",
    "JOB_FEDELTA_RACCONTI",
    "JOB_FIRMS_MONITORING",
    "JOB_FORECAST_HISTORY",
    "JOB_FORECAST_MONITORING",
    "JOB_HOURLY_MONITORING",
    "JOB_HTML_REPORT",
    "JOB_INGV_SYNC",
    "JOB_IOT_PARTITION_ROLLOVER",
    "JOB_IOT_ROLLUP",
    "JOB_LAB_AGENTS_HEARTBEAT",
    "JOB_LAB_DECIDER",
    "JOB_LAB_PLANNER",
    "JOB_LIVE_EVAL",
    "JOB_NIGHTLY",
    "JOB_NOWCAST_MONITORING",
    "JOB_PARTITIONS",
    "JOB_QUALITA_DATI",
    "JOB_RACCOLTA_EVENTI",
    "JOB_VERIFICA_EEA",
    "JOB_WORKER_HEARTBEAT",
    "JOB_WORKER_INTERRUZIONE",
]
