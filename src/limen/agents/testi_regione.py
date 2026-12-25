"""I testi delle regioni scritti da chi sta fuori: Claude, o un agente via MCP.

Limen non chiama nessun modello qui: dà i numeri e le regole di scrittura
(:func:`contesto`), e salva il testo solo se supera i controlli deterministici
(:func:`salva`). Un testo rifiutato non si salva e resta quello deterministico.
Si scrive solo ``spiegazioni_regione``: punteggi, classi e allerte non si toccano.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

from limen_agents.chat.registry import has_narrative, prompt_file, read_prompt
from limen_agents.chat.translator import same_numbers
from limen_agents.checks import allowed_numbers_from_text, evaluate_briefing
from limen_core.models.context import AggregateAssessment

from limen.agents.chat_agents.briefing import (
    MAX_WORDS,
    MIN_WORDS,
    BriefingAgent,
    briefing_di_ripiego,
)
from limen.api.jobs.ids import (
    JOB_FIRMS_MONITORING,
    JOB_HOURLY_MONITORING,
    JOB_NOWCAST_MONITORING,
)
from limen.config.settings import get_settings
from limen.core.confronto_bollettino import giorno_italiano
from limen.core.levels import level_reached
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import assessment_repo, job_runs_repo, spiegazioni_repo
from limen.data.repos.comune_alerts_repo import rome_today

log = get_logger(__name__)

_MODELLO = re.compile(r"[\w.:-]{1,60}")


class TestoRifiutatoError(ValueError):
    """Il testo non supera i controlli; ``motivi`` dice perché, uno per riga."""

    def __init__(self, motivi: Sequence[str]) -> None:
        super().__init__("; ".join(motivi))
        self.motivi = list(motivi)


class _NessunModello:
    """Il posto del modello in ``BriefingAgent``: qui serve solo il suo messaggio."""

    model = "nessuno"

    async def chat(self, *_: object, **__: object) -> str:
        raise RuntimeError("Limen non chiama modelli per i testi delle regioni")


def _classe(stato: AggregateAssessment) -> str:
    return stato.top_cells[0].level.value if stato.top_cells else "None"


def _numeri(stato: AggregateAssessment) -> str:
    """Quello che il modello legge, ed è anche il metro dei suoi numeri."""
    return BriefingAgent(_NessunModello()).user_message(stato, None)


def _merita(classe: str) -> bool:
    return level_reached({classe: 1}, get_settings().llm.briefing_min_level)


async def _da_scrivere(aoi_id: str, hazard: HazardType, classe: str) -> bool:
    if not _merita(classe):
        return False
    c_e = await spiegazioni_repo.leggi(aoi_id, hazard)
    return (
        c_e is None
        or c_e.ripiego
        or c_e.livello != classe
        or giorno_italiano(c_e.scritta) != rome_today()
    )


async def elenco() -> list[dict[str, str]]:
    """Le regioni da raccontare: da Moderato in su, senza un testo di oggi per la loro classe."""
    accesi = get_settings().hazards.enabled
    return [
        {"aoi_id": aoi_id, "hazard": hazard.value, "livello": classe}
        for (aoi_id, hazard), classe in sorted((await spiegazioni_repo.classi_attuali()).items())
        if hazard in accesi and has_narrative(hazard) and await _da_scrivere(aoi_id, hazard, classe)
    ]


async def contesto(aoi_id: str, hazard: HazardType) -> dict[str, Any] | None:
    """I numeri della regione, le regole per raccontarli e il testo deterministico."""
    stato = await assessment_repo.summary_for_region(aoi_id, hazard)
    regole = prompt_file("briefing", hazard)
    if stato is None or regole is None:
        return None
    return {
        "aoi_id": aoi_id,
        "hazard": hazard.value,
        "livello": _classe(stato),
        "da_scrivere": await _da_scrivere(aoi_id, hazard, _classe(stato)),
        "regole": read_prompt(regole),
        "regole_inglese": read_prompt("traduzione.en.md"),
        "numeri": _numeri(stato),
        "testo_deterministico": briefing_di_ripiego(stato),
    }


async def _corsa(aoi_id: str, hazard: HazardType) -> int:
    """L'ultima valutazione della regione, come la registra lo sweep."""
    corse = [
        c
        for job in (JOB_HOURLY_MONITORING, JOB_NOWCAST_MONITORING, JOB_FIRMS_MONITORING)
        for c in await job_runs_repo.finished_since(
            job, hours=get_settings().llm.briefing_lookback_hours, rilancia=True
        )
        if c.scope == aoi_id
        and c.status == "ok"
        and c.metrics.get("hazard") == hazard.value
        and isinstance(c.metrics.get("assessment_id"), int)
    ]
    if not corse:
        raise TestoRifiutatoError(["nessuna valutazione recente: aggiorna prima i dati"])
    ultima = max(corse, key=lambda c: c.finished_at or c.started_at)
    return int(ultima.metrics["assessment_id"])


def controlla(testo: str, testo_en: str, numeri: str) -> list[str]:
    """Pure: i motivi per rifiutare un testo; vuoto = si può salvare."""
    # Tutto il testo, comprese eventuali «Fonti»: qui non le aggiunge nessuno, e
    # un blocco escluso dal controllo sarebbe il posto dove nascondere un numero.
    motivi = list(
        evaluate_briefing(
            testo,
            allowed_numbers=allowed_numbers_from_text(numeri),
            min_words=MIN_WORDS,
            max_words=MAX_WORDS,
        ).violations
    )
    if testo_en and not same_numbers(testo, testo_en):
        motivi.append("la versione inglese non ha gli stessi numeri dell'italiano")
    if testo_en and testo_en == testo:
        motivi.append("la versione inglese è uguale all'italiano")
    return motivi


async def salva(
    aoi_id: str,
    hazard: HazardType,
    *,
    livello: str,
    testo: str,
    testo_en: str = "",
    modello: str,
) -> None:
    """Salva il testo, o solleva :class:`TestoRifiutatoError` senza scrivere niente.

    ``livello`` è quello letto in :func:`contesto`: se nel frattempo la classe è
    cambiata il testo racconta un'altra situazione.
    """
    testo, testo_en = testo.strip(), testo_en.strip()
    if not _MODELLO.fullmatch(modello):
        raise TestoRifiutatoError(["nome del modello non valido: lettere, cifre, punti, trattini"])
    stato = await assessment_repo.summary_for_region(aoi_id, hazard)
    if stato is None or not has_narrative(hazard):
        raise TestoRifiutatoError(["regione senza una valutazione per questo pericolo"])
    if _classe(stato) != livello:
        raise TestoRifiutatoError(
            [f"la classe è cambiata da {livello} a {_classe(stato)}: rileggi il contesto"]
        )
    if not _merita(livello):
        raise TestoRifiutatoError(["sotto la classe minima da raccontare"])
    numeri = _numeri(stato)
    if motivi := controlla(testo, testo_en, numeri):
        log.warning("testi_regione.rifiutato", aoi_id=aoi_id, hazard=hazard.value, motivi=motivi)
        raise TestoRifiutatoError(motivi)
    corsa = await _corsa(aoi_id, hazard)
    # Prima l'italiano: l'inglese vale solo se è più recente (`api/endpoints/risk.py`).
    for lingua, corpo in (("it", testo), ("en", testo_en)):
        if corpo:
            await spiegazioni_repo.scrivi(
                aoi_id=aoi_id,
                hazard=hazard,
                run_id=corsa,
                livello=livello,
                modello=modello,
                ripiego=False,
                testo=corpo,
                analisi=None,
                ingresso=numeri if lingua == "it" else None,
                lingua=lingua,
            )
    log.info("testi_regione.salvato", aoi_id=aoi_id, hazard=hazard.value, modello=modello)
