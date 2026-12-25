"""I testi delle regioni scritti da chi sta fuori: Claude, o un agente via MCP.

Limen non chiama nessun modello qui: dà i numeri e le regole di scrittura
(:func:`contesto`), e salva il testo solo se supera i controlli deterministici
(:func:`salva`). Un testo rifiutato non si salva e resta quello deterministico.
Si scrive solo ``spiegazioni_regione``: punteggi, classi e allerte non si toccano.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from limen_agents.chat.registry import has_narrative, prompt_file, read_prompt
from limen_agents.chat.translator import same_numbers
from limen_agents.checks import allowed_numbers_from_text, evaluate_briefing
from limen_core.models.context import AggregateAssessment
from limen_core.rain_grounding import check_rain_text

from limen.agents.chat_agents.briefing import (
    MAX_WORDS,
    MIN_WORDS,
    BriefingAgent,
    briefing_di_ripiego,
    fatti_pioggia,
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
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos import assessment_repo, job_runs_repo, spiegazioni_repo
from limen.data.repos.comune_alerts_repo import rome_today
from limen.demo.contratto import carica_contratto
from limen.demo.risposte import cerca_vietato

log = get_logger(__name__)

_MODELLO = re.compile(r"[\w.:-]{1,60}")
_CIFRE = re.compile(r"\d+")
#: Righe e parole di :func:`_numeri` con cifre che non sono misure.
_NON_MISURE = re.compile(r"^(?:Aoi|Model):.*$|\S+\|\d+\|\d+", re.MULTILINE)
_INDIRIZZO = re.compile(r"https?:|www\.", re.IGNORECASE)
_NON_PROSA = re.compile(r"[{}]|^\s*(?:[-*•]|#{1,6}\s)", re.MULTILINE)
_ALLARME_EN = re.compile(r"\b(?:emergency|catastroph\w+|evacuat\w+)\b", re.IGNORECASE)
#: Le formule che negano il pericolo: qui si raccontano solo regioni da Moderato
#: in su. È un elenco chiuso, non un giudizio sul senso del testo.
_RASSICURA = re.compile(
    r"\b(?:(?:nessun|alcun) (?:pericolo|rischio)|tranquill\w+|niente da temere"
    r"|no (?:danger|risk|hazard)|nothing to (?:worry|fear))\b",
    re.IGNORECASE,
)
#: Una quantità in lettere sfugge al confronto con i dati: le decine e oltre
#: sempre, le unità solo davanti a una misura.
_IN_LETTERE = re.compile(
    r"\b(?:(?:due|tre|quattro|cinque|sei|sette|otto|nove) (?:millimetri|mm|ore)"
    r"|dieci|undici|dodici|tredici|quattordici|quindici|sedici|diciassette|diciotto|diciannove"
    r"|venti|trenta|quaranta|cinquanta|sessanta|settanta|ottanta|novanta|cento|mille)\b",
    re.IGNORECASE,
)
_IN_LETTERE_EN = re.compile(
    r"\b(?:(?:two|three|four|five|six|seven|eight|nine) (?:millimet\w+|mm|hours)"
    r"|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety"
    r"|hundred|thousand)\b",
    re.IGNORECASE,
)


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
        "formato": (
            "Testo semplice in tutte e due le lingue: per l'inglese ignora la richiesta di "
            "rispondere in JSON. Ogni quantità in cifre, e solo quelle di `numeri`."
        ),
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
        and c.metrics.get("hazard", DEFAULT_HAZARD.value) == hazard.value
        and isinstance(c.metrics.get("assessment_id"), int)
    ]
    if not corse:
        raise TestoRifiutatoError(["nessuna valutazione recente: aggiorna prima i dati"])
    ultima = max(corse, key=lambda c: c.finished_at or c.started_at)
    return int(ultima.metrics["assessment_id"])


def _ammessi(numeri: str) -> set[str]:
    """I numeri che il testo può citare: solo quelli dei dati.

    Gli id delle celle, l'AOI e la versione del modello portano cifre che non sono
    misure. E ``allowed_numbers_from_text`` ammette sempre 24, 48, 72, 90…: qui un
    «90 mm» che i dati non hanno finirebbe sul sito.
    """
    misure = _NON_MISURE.sub(" ", numeri)
    sempre = allowed_numbers_from_text("") - set(_CIFRE.findall(misure))
    return allowed_numbers_from_text(misure) - sempre


def controlla(
    testo: str,
    testo_en: str,
    numeri: str,
    *,
    pioggia: Sequence[Mapping[str, float]] | None = None,
) -> list[str]:
    """Pure: i motivi per rifiutare un testo; vuoto = si può salvare.

    ``pioggia``: gli eventi di pioggia dei dati (frane), per confrontare ogni
    numero con la sua unità; ``None`` per gli altri pericoli.
    """
    # Tutto il testo, comprese eventuali «Fonti»: qui non le aggiunge nessuno, e
    # un blocco escluso dal controllo sarebbe il posto dove nascondere un numero.
    motivi = list(
        evaluate_briefing(
            testo, allowed_numbers=_ammessi(numeri), min_words=MIN_WORDS, max_words=MAX_WORDS
        ).violations
    )
    if pioggia is not None:
        try:
            sbagliati = [m.said for m in check_rain_text(testo, list(pioggia))]
        except ValueError:
            sbagliati = ["un numero illeggibile"]
        if sbagliati:
            motivi.append(f"pioggia, durata o intensità che i dati non hanno: {sbagliati}")
    if in_lettere := _IN_LETTERE.findall(testo):
        motivi.append(f"quantità scritte in lettere, da scrivere in cifre: {in_lettere}")
    vietati = carica_contratto().vietati
    for lingua, corpo in (("italiano", testo), ("inglese", testo_en)):
        if cerca_vietato(corpo, vietati) or _INDIRIZZO.search(corpo):
            motivi.append(f"{lingua}: contiene un indirizzo, un'email o un percorso")
        if trovate := _RASSICURA.findall(corpo):
            motivi.append(f"{lingua}: rassicura più di quanto dicano i dati: {trovate}")
    if testo_en:
        motivi += _controlla_inglese(testo, testo_en)
    return motivi


def _controlla_inglese(testo: str, testo_en: str) -> list[str]:
    motivi = []
    if not same_numbers(testo, testo_en):
        motivi.append("inglese: non ha gli stessi numeri dell'italiano")
    if testo_en == testo:
        motivi.append("inglese: è uguale all'italiano")
    # Una traduzione vera sta vicino alla lunghezza dell'originale.
    if not 0.6 <= len(testo_en.split()) / max(len(testo.split()), 1) <= 1.6:
        motivi.append("inglese: lunghezza troppo diversa dall'italiano")
    if _NON_PROSA.search(testo_en):
        motivi.append("inglese: dev'essere prosa, senza JSON, elenchi o titoli")
    if allarmi := _ALLARME_EN.findall(testo_en):
        motivi.append(f"inglese: termini di allarme vietati: {allarmi}")
    if lettere := _IN_LETTERE_EN.findall(testo_en):
        motivi.append(f"inglese: quantità scritte in lettere: {lettere}")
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
    pioggia = fatti_pioggia(stato) if hazard is DEFAULT_HAZARD else None
    if motivi := controlla(testo, testo_en, numeri, pioggia=pioggia):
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
