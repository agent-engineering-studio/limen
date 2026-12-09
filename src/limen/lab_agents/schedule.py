"""Gli orari dei job con un modello, una volta sola per lo scheduler e per la pagina.

`register_ai_jobs` costruisce i trigger da qui, e la dashboard del laboratorio
(`#/lab`) ne calcola la prossima corsa: la stessa regola, letta dagli stessi
settings. Modulo puro: niente modelli, niente database, niente APScheduler,
così l'API lo importa senza caricare l'AI.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from limen.api.jobs.ids import (
    JOB_BRIEFING_ENRICHMENT,
    JOB_FEDELTA_RACCONTI,
    JOB_LAB_DECIDER,
    JOB_LAB_PLANNER,
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.config.settings import Settings

#: La qualità dei dati gira tante ore dopo l'inizio della notte del core: ne
#: legge gli errori di stanotte, quando i passi lunghi sono in genere finiti.
DOPO_LA_NOTTE_ORE = 3


@dataclass(frozen=True, slots=True)
class AiJob:
    """Un job del servizio `lab-agents`: cosa fa, quando, e con quali ruoli.

    ``interval_minutes`` per i job a intervallo, ``hour_utc``/``minute`` per
    quelli giornalieri. ``origins`` sono i valori di ``spesa_llm.origine`` che
    il job scrive: da lì si legge il modello che ha risposto."""

    job_id: str
    description: str
    origins: tuple[str, ...]
    interval_minutes: int | None = None
    hour_utc: int | None = None
    minute: int = 0

    @property
    def kind(self) -> str:
        return "interval" if self.interval_minutes is not None else "daily"

    def next_run(self, now: datetime, last_started: datetime | None) -> datetime | None:
        """La prossima corsa secondo il trigger.

        Giornaliero: il prossimo ``hour_utc:minute`` UTC dopo ``now``. A
        intervallo: un intervallo dopo l'ultima partenza; senza partenze note
        non si sa (il primo giro parte un intervallo dopo l'avvio del servizio)."""
        if self.interval_minutes is not None:
            if last_started is None:
                return None
            return last_started + timedelta(minutes=self.interval_minutes)
        assert self.hour_utc is not None
        candidate = now.replace(hour=self.hour_utc, minute=self.minute, second=0, microsecond=0)
        return candidate if candidate > now else candidate + timedelta(days=1)

    def last_due(self, now: datetime) -> datetime | None:
        """L'ultima corsa giornaliera che il trigger avrebbe fatto entro ``now``;
        ``None`` per i job a intervallo, che dopo un riavvio ripartono da soli."""
        if self.interval_minutes is not None:
            return None
        assert self.hour_utc is not None
        candidate = now.replace(hour=self.hour_utc, minute=self.minute, second=0, microsecond=0)
        return candidate if candidate <= now else candidate - timedelta(days=1)


def ai_jobs(settings: Settings) -> list[AiJob]:
    """I job con un modello, nell'ordine in cui `lab-agents` li registra."""
    llm = settings.llm
    return [
        AiJob(
            JOB_BRIEFING_ENRICHMENT,
            "Racconta in italiano le regioni salite di classe: analisi del rischio "
            "e bollettino, scritti in `spiegazioni_regione`. Ogni regione al più "
            "una volta per cambio di classe o dopo il tempo minimo.",
            ("RiskAnalyst", "Briefing"),
            interval_minutes=llm.briefing_interval_minutes,
        ),
        AiJob(
            JOB_FEDELTA_RACCONTI,
            "Il revisore di fedeltà: un campione dei racconti della giornata "
            "confrontato con i numeri del motore, in un Message Batch su Claude.",
            (JOB_FEDELTA_RACCONTI,),
            hour_utc=llm.fedelta_ora_utc,
        ),
        AiJob(
            JOB_RACCOLTA_EVENTI,
            "Legge la stampa dei giorni scorsi, estrae frane, alluvioni e incendi "
            "con luogo e data, e li porta nelle verifiche.",
            (JOB_RACCOLTA_EVENTI,),
            hour_utc=llm.eventi_ora_utc,
            minute=10,
        ),
        AiJob(
            JOB_QUALITA_DATI,
            "Il riepilogo sulla qualità dei dati della notte, con una sintesi "
            "dell'AI se il modello risponde.",
            ("Briefing",),
            hour_utc=(settings.scheduler.nightly_hour_utc + DOPO_LA_NOTTE_ORE) % 24,
        ),
        AiJob(
            JOB_LAB_PLANNER,
            "Il planner del laboratorio: una sessione al giorno, un pericolo a "
            "rotazione, propone misure entro i tetti giornalieri; le decide il "
            "decisore AI.",
            ("Planner",),
            hour_utc=settings.lab.planner_hour_utc,
        ),
        AiJob(
            JOB_LAB_DECIDER,
            "Decide su proposte, esperimenti e parametri dentro i cancelli; ricorda gli esiti.",
            ("Decider",),
            interval_minutes=settings.lab.decider_interval_minutes,
        ),
    ]


__all__ = ["DOPO_LA_NOTTE_ORE", "AiJob", "ai_jobs"]
