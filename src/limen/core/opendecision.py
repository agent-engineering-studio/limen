"""Limen come situation room di OpenDecision (#768): il protocollo delle applicazioni 1.1.

OpenDecision registra un'applicazione come server MCP con quattro strumenti;
Limen li serve su ``limen-ops`` (``OPENDECISION__MCP_TOOLS=true``):

* ``describe_application`` — ``profile: "situation_room"``, quattro ambiti
  (frane, alluvioni, incendi, multirischio) con criteri e controlli;
* ``gather_evidence`` — per un **comune** (``kind: "comune"``, codice ISTAT),
  una **cella** (``kind: "cell"``, ``aoi|riga|colonna``) o una **regione**
  (``kind: "aoi"``), le prove con fonte e data tratte dalla situazione
  dell'oggetto (:mod:`limen.core.situation`) e le «cose non note», cioè ciò
  che si è cercato senza trovarlo. Le opzioni della decisione non si
  leggono: Limen non le ordina né le valuta;
* ``on_decision`` — due azioni in sola lettura: il collegamento alla pagina
  dell'oggetto e il messaggio **CAP 1.2** della sua situazione
  (``GET /api/situation/cap/{kind}/{id}``, ``status`` Exercise, costruito da
  :func:`limen.core.standard.cap.messaggio_situazione`). Il CAP si
  restituisce, **non si invia**: diffonderlo è dell'operatore, con i suoi
  canali. **Limen non scrive niente**: non ha utenti né sessioni (epica #69),
  la notifica porta il nome di chi firma (un dato personale che qui non
  serve) e conservarla vorrebbe una tabella e una retention che nessuno ha
  chiesto. Così la consegna «almeno una volta» è già idempotente;
* ``report_outcome`` — propone gli eventi verificati nel comune prima e dopo
  la firma, su finestre uguali (solo per un comune: il registro si legge per
  comune). Le classi di pericolo di allora no: la retention di
  ``risk_assessments`` le cancella in 14 giorni.

**Le forme non sono copiate** da ``opendecision_api/applications/protocol.py``:
OpenDecision non ha ancora una licenza («da definire»), e un modulo senza
licenza non entra in un codice EUPL-1.2. Questi modelli riscrivono i limiti
documentati in ``docs/protocollo-applicazioni.md`` di OpenDecision (versione
1.1); i test controllano che ciò che Limen restituisce li rispetti.

Nessun numero nuovo: ogni cifra viene dai repo, attraverso la situazione.
Tutto è in sola lettura e degrada a un risultato vuoto con le sue «cose non
note», mai a un errore.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from limen.config.settings import Settings, get_settings
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.situation import (
    DISCLAIMER,
    HAZARD_LABEL_IT,
    ID_PATTERNS,
    LEVEL_LABEL_IT,
    LIMEN_SOURCE_LABELS,
    Situation,
    load_object_situation,
    public_base_url,
)

log = get_logger(__name__)

PROTOCOL_VERSION = "1.1"
APP_NAME = "Limen"
EVIDENCE_MAX = 50
UNKNOWNS_MAX = 20
UNKNOWN_CHARS = 500
URL_MAX = 2048

_ID = r"^[a-z][a-z0-9_-]{0,39}$"
_VERSIONE = re.compile(r"1(\.\d+)*")
_NON_SICURI = re.compile(r"[\s\x00-\x1f\x7f-\x9f]")


def supported(version: object) -> bool:
    """``1`` o ``1.<cifre>…`` dopo ``strip()``: la parte maggiore è 1."""
    return isinstance(version, str) and _VERSIONE.fullmatch(version.strip()) is not None


def check_url(value: str) -> str:
    """La regola unica degli indirizzi del protocollo: http(s), host, niente credenziali."""
    from urllib.parse import urlsplit

    value = value.strip()
    if not value or len(value) > URL_MAX or _NON_SICURI.search(value):
        raise ValueError("indirizzo non valido")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("indirizzo non http/https")
    if parts.username is not None or parts.password is not None:
        raise ValueError("indirizzo con utente o password")
    return value


Url = Annotated[str, AfterValidator(check_url)]


class ObjectRef(BaseModel):
    kind: str = Field(pattern=_ID)
    id: str = Field(min_length=1, max_length=200)
    label: str = Field(min_length=1, max_length=200)
    url: str = ""


class Criterion(BaseModel):
    id: str
    question: str
    levels: list[str] | None = None
    weight: float = Field(default=1.0, ge=0, le=10)


class Check(BaseModel):
    id: str = Field(pattern=_ID)
    question: str = Field(min_length=5, max_length=500)


class Domain(BaseModel):
    id: str = Field(pattern=_ID)
    label: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    examples: list[str] = Field(default_factory=list, max_length=10)
    framer_hint: str = Field(default="", max_length=2000)
    criteria: list[Criterion] = Field(default_factory=list, max_length=12)
    notice: str = Field(default="", max_length=500)
    red_flag_checks: list[Check] = Field(default_factory=list, max_length=10)


class Description(BaseModel):
    protocol_version: str
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(max_length=40)
    profile: Literal["application", "situation_room"] = "situation_room"
    domains: list[Domain] = Field(max_length=20)


class Evidence(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    source_label: str = Field(min_length=1, max_length=200)
    source_url: Url
    measured_at: date | None = None


class EvidenceResult(BaseModel):
    evidence: list[Evidence] = Field(max_length=EVIDENCE_MAX)
    unknowns: list[Annotated[str, Field(max_length=UNKNOWN_CHARS)]] = Field(max_length=UNKNOWNS_MAX)


class Action(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    url: Url
    status: Literal["started", "completed", "failed"]


class ActionsResult(BaseModel):
    actions: list[Action] = Field(max_length=20)


class Measure(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    before: str = Field(max_length=100)
    after: str = Field(max_length=100)
    measured_before: date | None = None
    measured_after: date | None = None
    source_label: str = Field(min_length=1, max_length=200)
    source_url: Url


class OutcomeProposal(BaseModel):
    text: str = Field(default="", max_length=2000)
    measures: list[Measure] = Field(default_factory=list, max_length=20)


class DecisionNotice(BaseModel):
    """Della notifica si leggono solo id, oggetto e data di firma.

    Testo della decisione, motivazione e nome di chi firma arrivano ma non
    servono a Limen: non si leggono, non si registrano, non si conservano.
    """

    model_config = {"extra": "ignore"}

    id: str
    object: ObjectRef
    signed_at: datetime


# --- ambiti ---------------------------------------------------------------

#: L'ambito e i pericoli di cui porta le prove. Un ambito vuoto o di un'altra
#: applicazione vale «multirischio»: OpenDecision chiama ogni applicazione
#: attiva, anche quando la decisione non ha un suo ambito.
DOMAIN_HAZARDS: dict[str, tuple[str, ...]] = {
    "frane": (HazardType.LANDSLIDE.value,),
    "alluvioni": (HazardType.FLOOD.value,),
    "incendi": (HazardType.WILDFIRE.value,),
    "multirischio": tuple(h.value for h in HazardType),
}
#: Il bollettino DPC è di criticità idrogeologica e idraulica: non dice
#: niente degli incendi.
_DPC_HAZARDS = frozenset({HazardType.LANDSLIDE.value, HazardType.FLOOD.value})

_CRITERI = [
    Criterion(
        id="esposizione",
        question="Quante persone e quali beni stanno dove il pericolo è più alto?",
    ),
    Criterion(
        id="urgenza-72h",
        question="Che cosa cambia nelle prossime 72 ore, secondo le previsioni?",
    ),
    Criterion(
        id="reversibilita",
        question="La scelta si può correggere se la situazione cambia?",
    ),
    Criterion(
        id="dati-mancanti",
        question="Su quali pericoli mancano i dati, e quanto pesa non saperlo?",
    ),
]
_CONTROLLI = [
    Check(
        id="allerta-ufficiale",
        question="La scelta ignora un'allerta ufficiale della Protezione Civile in corso?",
    ),
    Check(
        id="non-misurato",
        question="La scelta tratta come tranquilla una zona che Limen non ha potuto misurare?",
    ),
    Check(
        id="stima-come-allerta",
        question="La scelta presenta la stima di Limen come un'allerta ufficiale?",
    ),
]
_AVVISO = (
    "Limen porta stime di pericolo con fonte e data, non allerte né raccomandazioni: "
    "per le allerte fanno fede la Protezione Civile e i Centri Funzionali regionali."
)


def _domain(id_: str, label: str, description: str, examples: list[str], hint: str) -> Domain:
    return Domain(
        id=id_,
        label=label,
        description=description,
        examples=examples,
        framer_hint=hint,
        criteria=_CRITERI,
        notice=_AVVISO,
        red_flag_checks=_CONTROLLI,
    )


DOMAINS: tuple[Domain, ...] = (
    _domain(
        "frane",
        "Frane",
        "Decisioni sul territorio di un comune esposto a frane.",
        ["Chiudiamo la strada sotto il versante di [comune] nei prossimi giorni?"],
        "Fai emergere la classe di oggi e il picco a 72 ore, l'allerta DPC della zona e "
        "i residenti nelle aree P3+P4.",
    ),
    _domain(
        "alluvioni",
        "Alluvioni",
        "Decisioni sul territorio di un comune esposto ad alluvioni.",
        ["Teniamo aperto il sottopasso di [comune] con le piogge previste?"],
        "Fai emergere la classe di oggi e il picco a 72 ore, l'allerta DPC della zona e "
        "i residenti nelle aree idrauliche P2.",
    ),
    _domain(
        "incendi",
        "Incendi boschivi",
        "Decisioni sul territorio di un comune esposto a incendi boschivi.",
        ["Autorizziamo gli abbruciamenti agricoli a [comune] questa settimana?"],
        "Fai emergere la classe di oggi e il picco a 72 ore e gli incendi verificati.",
    ),
    _domain(
        "multirischio",
        "Multirischio",
        "Decisioni che toccano più pericoli naturali nello stesso comune.",
        ["Confermiamo l'evento all'aperto di [comune] per sabato?"],
        "Fai emergere tutti i pericoli insieme, e quelli su cui mancano i dati.",
    ),
)


def describe(version: str) -> dict[str, Any]:
    """Il risultato di ``describe_application``."""
    return Description(
        protocol_version=PROTOCOL_VERSION,
        name=APP_NAME,
        version=version[:40],
        domains=list(DOMAINS),
    ).model_dump(mode="json")


# --- prove ----------------------------------------------------------------

_DPC_COLORE = {
    0: "nessuna allerta",
    1: "allerta gialla",
    2: "allerta arancione",
    3: "allerta rossa",
}


def _num(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def _int(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _livello(level: str) -> str:
    return LEVEL_LABEL_IT.get(level, level)


def _data(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def evidence_from_situation(
    situation: Situation, domain: str, *, base_url: str, events_max: int = 20
) -> tuple[list[Evidence], list[str]]:
    """Le prove e le «cose non note» di un oggetto (comune, cella, regione) per un ambito. Pura."""
    wanted = DOMAIN_HAZARDS.get(domain, DOMAIN_HAZARDS["multirischio"])
    kind = situation.object.kind
    nome = situation.object.label
    limen_url = situation.object.url
    limen_label = LIMEN_SOURCE_LABELS[kind]
    dove = {"comune": "del comune", "cell": "", "aoi": "della regione"}[kind]
    evidence: list[Evidence] = []
    unknowns: list[str] = []
    if domain and domain not in DOMAIN_HAZARDS:
        unknowns.append(f"L'ambito «{domain[:80]}» non è di Limen: prove su tutti i pericoli.")

    presenti = {h.hazard: h for h in situation.hazards}
    for hazard in wanted:
        label = HAZARD_LABEL_IT.get(hazard, hazard)
        h = presenti.get(hazard)
        if h is None:
            unknowns.append(f"{label}: pericolo non valutato da questa installazione di Limen.")
            continue
        coda = " Stima di Limen, non un'allerta ufficiale."
        if h.attribution:
            coda += f" {h.attribution}."
        c = h.current
        if c.measured and c.level is not None and c.score is not None:
            testo = (
                f"{label} a {nome}, adesso: classe {_livello(c.level)} "
                f"(punteggio {_num(c.score)} sulla cella"
                + (f" peggiore {dove})." if dove else ").")
            )
            if c.cells is not None and c.unmeasured_cells:
                testo += (
                    f" {_int(c.unmeasured_cells)} celle su {_int(c.cells)} senza il dato: "
                    "non contano come tranquille."
                )
                unknowns.append(
                    f"{label}: {_int(c.unmeasured_cells)} celle di {nome} non misurate."
                )
        else:
            testo = (
                f"{label} a {nome}, adesso: non misurato. All'ultimo calcolo mancava un dato "
                "in ingresso: non vuol dire assenza di pericolo."
            )
            unknowns.append(f"{label}: lo stato attuale a {nome} non è misurato.")
        evidence.append(
            Evidence(
                text=testo + coda,
                source_label=limen_label,
                source_url=limen_url,
                measured_at=c.computed_at.date() if c.computed_at else None,
            )
        )
        p = h.forecast_72h
        if p is not None:
            testo = (
                f"{label} a {nome}, prossime 72 ore: picco previsto {_livello(p.level)} "
                f"(punteggio {_num(p.score)}) a +{p.horizon_h} h, valido per "
                f"{p.target_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC."
            )
        else:
            testo = f"{label} a {nome}, prossime 72 ore: {h.forecast_note}"
        if p is not None and h.forecast_unmeasured_cells:
            testo += f" {h.forecast_unmeasured_cells} celle previste non misurate."
        evidence.append(
            Evidence(
                text=testo + coda,
                source_label=limen_label,
                source_url=limen_url,
                measured_at=h.forecast_run_at.date() if h.forecast_run_at else None,
            )
        )
        if h.forecast_unmeasured_cells:
            unknowns.append(
                f"{label}: {h.forecast_unmeasured_cells} celle di {nome} previste senza il dato."
            )

    if kind != "comune":
        # Allerta DPC, esposizione ed eventi si leggono per comune: qui non
        # si sono cercati, e dirli «non trovati» sarebbe falso.
        unknowns.append(
            f"Allerta DPC, esposizione ISPRA ed eventi verificati: Limen li legge per comune, "
            f"non per {'una cella' if kind == 'cell' else 'una regione'}. Chiedi la "
            "situazione del comune."
        )
    elif _DPC_HAZARDS.intersection(wanted):
        a = situation.official_alert
        if a is not None:
            giorni = [
                f"{quando} ({g.valid_on}) {_DPC_COLORE.get(g.level, str(g.level))}"
                for quando, g in (("oggi", a.today), ("domani", a.tomorrow))
                if g is not None
            ]
            evidence.append(
                Evidence(
                    text=(
                        f"Bollettino ufficiale di criticità per la zona {a.zone}, emesso il "
                        f"{a.issued_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC: "
                        + ("; ".join(giorni) or "nessun giorno nel bollettino")
                        + "."
                    ),
                    source_label=a.source_label,
                    source_url=a.source_url,
                    measured_at=a.issued_at.date(),
                )
            )
        else:
            unknowns.append(
                f"Bollettino DPC per la zona di {nome}: cercato, non trovato (non importato "
                "o comune fuori dalle zone di allerta)."
            )

    e = situation.exposure
    frane = HazardType.LANDSLIDE.value in wanted
    alluvioni = HazardType.FLOOD.value in wanted
    comune = kind == "comune"
    if e is not None and (frane or alluvioni):
        parti = []
        if frane and e.residents_landslide_p3p4 is not None:
            parti.append(
                f"{_int(e.residents_landslide_p3p4)} residenti in aree a pericolosità frana P3+P4"
            )
        if alluvioni and e.residents_hydraulic_p2 is not None:
            parti.append(
                f"{_int(e.residents_hydraulic_p2)} residenti in aree a pericolosità idraulica P2"
            )
        if parti:
            totale = f" su {_int(e.residents)}" if e.residents is not None else ""
            attribuzione = f" {e.attribution}." if e.attribution else ""
            evidence.append(
                Evidence(
                    text=f"Esposizione a {nome}: " + "; ".join(parti) + f"{totale}."
                    " Dice quanto pesa un evento, non se arriverà." + attribuzione,
                    source_label=e.source_label,
                    source_url=e.source_url,
                    measured_at=_data(e.updated),
                )
            )
    if comune and e is None and (frane or alluvioni):
        unknowns.append(f"Esposizione ISPRA di {nome}: cercata, non ancora importata.")

    registro = situation.verified_events or []
    eventi = [v for v in registro if v.hazard in wanted][:events_max]
    verifiche = f"{base_url}/#/verifiche"
    for v in eventi:
        evidence.append(
            Evidence(
                text=(
                    f"Evento verificato: {HAZARD_LABEL_IT.get(v.hazard, v.hazard).lower()} il "
                    f"{v.event_at.astimezone(UTC):%Y-%m-%d} a {v.place}. Confronto con le "
                    f"previsioni di Limen: {v.outcome.replace('_', ' ')}."
                ),
                source_label=(
                    "Fonte dell'evento" if v.source_urls else "Registro delle verifiche di Limen"
                ),
                source_url=v.source_urls[0] if v.source_urls else verifiche,
                measured_at=v.event_at.date(),
            )
        )
    if comune and not eventi:
        unknowns.append(
            f"Eventi verificati a {nome} negli ultimi {situation.verified_events_window_days} "
            "giorni: nessuno nel registro di Limen, che raccoglie la cronaca verificata e non "
            "ogni evento."
        )

    evidence.append(
        Evidence(
            text="Avvertenza: " + DISCLAIMER,
            source_label=limen_label,
            source_url=limen_url,
            measured_at=situation.generated_at.date(),
        )
    )
    return evidence[:EVIDENCE_MAX], [u[:UNKNOWN_CHARS] for u in unknowns][:UNKNOWNS_MAX]


def _result(evidence: Sequence[Evidence], unknowns: Sequence[str]) -> dict[str, Any]:
    return EvidenceResult(evidence=list(evidence), unknowns=list(unknowns)).model_dump(mode="json")


def _object(obj: Any) -> ObjectRef | None:
    """L'oggetto se è un comune, una cella o una regione con un id valido, o ``None``."""
    try:
        ref = ObjectRef.model_validate(obj)
    except ValidationError:
        return None
    pattern = ID_PATTERNS.get(ref.kind)
    if pattern is None or re.fullmatch(pattern, ref.id.strip()) is None:
        return None
    return ref


def _comune(obj: Any) -> ObjectRef | None:
    """L'oggetto se è un comune con un codice ISTAT valido, altrimenti ``None``."""
    ref = _object(obj)
    return ref if ref is not None and ref.kind == "comune" else None


_OGGETTO = (
    "Limen risponde per un comune (kind «comune», codice ISTAT a sei cifre), una cella "
    "(kind «cell», id «aoi|riga|colonna») o una regione (kind «aoi», id della regione)."
)
_OGGETTO_COMUNE = (
    "Limen propone l'esito per un comune: oggetto con kind «comune» e il codice ISTAT a sei "
    "cifre come id."
)
_NOMI_KIND = {"comune": "Il comune", "cell": "La cella", "aoi": "La regione"}


async def gather_evidence(
    protocol_version: str,
    obj: Any,
    domain: str = "",
    *,
    settings: Settings | None = None,
    loader: Callable[..., Any] = load_object_situation,
) -> dict[str, Any]:
    """Il risultato di ``gather_evidence``. Non solleva: degrada a prove vuote."""
    settings = settings or get_settings()
    if not supported(protocol_version):
        versione = str(protocol_version)[:20]
        return _result([], [f"Versione del protocollo «{versione}» non supportata."])
    ref = _object(obj)
    if ref is None:
        return _result([], [_OGGETTO])
    timeout = settings.opendecision.timeout_s
    try:
        situation = await asyncio.wait_for(
            loader(ref.kind, ref.id.strip(), settings=settings), timeout=timeout
        )
    except TimeoutError:
        log.warning("integration.degraded", source="opendecision", reason="timeout")
        return _result([], [f"Limen non ha letto la situazione entro {timeout:g} s."])
    except Exception as exc:
        log.warning("integration.degraded", source="opendecision", error=type(exc).__name__)
        return _result([], ["Limen non è riuscito a leggere la situazione dell'oggetto."])
    if situation is None:
        return _result(
            [], [f"{_NOMI_KIND[ref.kind]} {ref.id.strip()} non è tra quelli che Limen valuta."]
        )
    evidence, unknowns = evidence_from_situation(
        situation, domain, base_url=public_base_url(settings)
    )
    return _result(evidence, unknowns)


# --- decisione ed esito ----------------------------------------------------


def _notice(decision: Any) -> DecisionNotice | None:
    try:
        return DecisionNotice.model_validate(decision)
    except ValidationError:
        return None


def cap_url(base_url: str, kind: str, object_id: str) -> str:
    """Dove si legge il CAP 1.2 della situazione di un oggetto."""
    return f"{base_url}/api/situation/cap/{quote(kind, safe='')}/{quote(object_id, safe='')}"


async def on_decision(
    protocol_version: str,
    decision: Any,
    *,
    settings: Settings | None = None,
    loader: Callable[..., Any] = load_object_situation,
) -> dict[str, Any]:
    """Il risultato di ``on_decision``: il link all'oggetto e il suo CAP, nessuna scrittura.

    La situazione si legge solo per sapere che l'oggetto esiste e per il suo
    indirizzo; il CAP non si invia a nessuno. Situazione illeggibile ⇒
    nessuna azione, mai un errore.
    """
    settings = settings or get_settings()
    n = _notice(decision)
    ref = _object(n.object.model_dump()) if n is not None else None
    if not supported(protocol_version) or ref is None:
        return ActionsResult(actions=[]).model_dump(mode="json")
    log.info("opendecision.on_decision", object_kind=ref.kind)
    object_id = ref.id.strip()
    try:
        situation = await asyncio.wait_for(
            loader(ref.kind, object_id, settings=settings),
            timeout=settings.opendecision.timeout_s,
        )
    except Exception as exc:
        log.warning("integration.degraded", source="opendecision", error=type(exc).__name__)
        return ActionsResult(actions=[]).model_dump(mode="json")
    if situation is None:
        return ActionsResult(actions=[]).model_dump(mode="json")
    nome = situation.object.label[:120]
    return ActionsResult(
        actions=[
            Action(
                label=f"Situazione di {nome} su Limen (sola lettura)",
                url=situation.object.url,
                status="completed",
            ),
            Action(
                label=f"Messaggio CAP 1.2 della situazione di {nome} (esercitazione, non inviato)",
                url=cap_url(public_base_url(settings), ref.kind, object_id),
                status="completed",
            ),
        ]
    ).model_dump(mode="json")


_OUTCOME_TEXT = (
    "Proposta di Limen: gli eventi verificati nel comune, sullo stesso numero di giorni "
    "prima e dopo la firma. Le classi di pericolo di allora non si confrontano: Limen non "
    "le conserva oltre 14 giorni. La conferma o la correzione spettano all'operatore."
)


def _conteggio(rows: Sequence[dict[str, Any]], hazard: str, limit: int) -> str:
    n = sum(1 for r in rows if r["hazard"] == hazard)
    return f"almeno {n}" if len(rows) >= limit else str(n)


async def report_outcome(
    protocol_version: str,
    decision: Any,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
    reader: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Il risultato di ``report_outcome``: una proposta, mai un esito registrato."""
    from limen.data.repos import verifiche_eventi_repo

    settings = settings or get_settings()
    reader = reader or verifiche_eventi_repo.per_comune
    now = now or datetime.now(UTC)
    n = _notice(decision)
    ref = _comune(n.object.model_dump()) if n is not None else None
    if not supported(protocol_version) or n is None or ref is None:
        return OutcomeProposal(text=_OGGETTO_COMUNE).model_dump(mode="json")
    firmata = n.signed_at if n.signed_at.tzinfo else n.signed_at.replace(tzinfo=UTC)
    finestra = min(max(now - firmata, timedelta(0)), timedelta(days=365))
    istat = ref.id.strip()
    try:
        prima, dopo = await asyncio.wait_for(
            asyncio.gather(
                reader(istat, dal=firmata - finestra, al=firmata),
                reader(istat, dal=firmata, al=now),
            ),
            timeout=settings.opendecision.timeout_s,
        )
    except Exception as exc:
        log.warning("integration.degraded", source="opendecision", error=type(exc).__name__)
        return OutcomeProposal(
            text="Limen non è riuscito a leggere il registro delle verifiche."
        ).model_dump(mode="json")
    verifiche = f"{public_base_url(settings)}/#/verifiche"
    misure = [
        Measure(
            label=f"Eventi verificati ({HAZARD_LABEL_IT[h].lower()}) a {ref.label[:100]}",
            before=_conteggio(prima, h, 50),
            after=_conteggio(dopo, h, 50),
            measured_before=firmata.date(),
            measured_after=now.date(),
            source_label="Registro delle verifiche di Limen",
            source_url=verifiche,
        )
        for h in HAZARD_LABEL_IT
    ]
    return OutcomeProposal(text=_OUTCOME_TEXT, measures=misure).model_dump(mode="json")
