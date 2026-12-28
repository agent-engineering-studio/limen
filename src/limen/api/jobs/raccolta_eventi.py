"""La raccolta quotidiana degli eventi dalla stampa (#347, epica #345).

Il truth set del traguardo — il 90 % degli eventi della cronaca previsti a
72 h — si riempiva solo quando qualcuno lanciava il fact check a mano, e
``risk_assessments`` dimentica tutto dopo 14 giorni: un evento non verificato
in tempo non è più misurabile. Ogni mattina, a ``LLM__EVENTI_ORA_UTC``:

1. **ricerca** — Google News RSS per le parole di ogni pericolo, sugli ultimi
   ``LLM__EVENTI_GIORNI``;
2. **estrazione** — un batch di Claude dice quali titoli raccontano un evento
   nuovo, dove e quando (``EstrattoreEventi``); con
   ``LLM__EVENTS_EXTRACTOR=chat`` lo fa il ruolo ``Extractor`` della fabbrica,
   dal gateway (``EstrattoreEventiChat``);
3. **verifica**, in codice — due testate diverse e un comune che si risolve.
   Un evento con una testata sola ha una ricerca mirata per comune (la
   ricerca larga trova spesso un articolo per evento: 12 eventi su 15 il
   29 ottobre 2026);
   ogni candidato, verificato o no, resta in ``candidati_eventi``, e un
   evento con una testata sola diventa verità quando ne arriva una seconda;
4. **misura** — ``anticipo.sql`` e le regole dell'esito, le stesse del fact
   check a mano, in ``verifiche_eventi`` (e ``landslide_events`` per le frane).

Gli articoli della pagina pubblica restano manuali: pubblicare chiede una
persona. Il modello scrive solo quali eventi riporta la stampa; punteggi e
soglie non li vede.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from limen.agents.chat_agents.estrattore_eventi import (
    NOME_PERICOLO,
    EstrattoreEventi,
    EstrattoreEventiChat,
    EventoEstratto,
)
from limen.agents.llm_factory import budget
from limen.agents.llm_factory.base import ChatClient, LlmClientFactory
from limen.api.jobs.ids import JOB_RACCOLTA_EVENTI
from limen.cli.registra_verifica import frana_da_verifica
from limen.config.settings import Settings
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.verifiche.esito import esito
from limen.data.db import acquire, connessione_dedicata
from limen.data.repos import (
    anticipo_repo,
    candidati_eventi_repo,
    radar_piogge_rare_repo,
    verifiche_eventi_repo,
)
from limen.data.repos.candidati_eventi_repo import Candidato
from limen.data.repos.landslide_events_repo import upsert_many as landslide_upsert
from limen.data.repos.verifiche_eventi_repo import VerificaEvento
from limen.integrations.notizie.google_news import Titolo, cerca
from limen.lab_agents.dependencies import LabAgentsDependencies

log = get_logger(__name__)

#: Le parole della skill `limen-fact-check`, §1.
PAROLE: dict[HazardType, tuple[str, ...]] = {
    HazardType.LANDSLIDE: ("frana", "smottamento", "colata di fango", "movimento franoso"),
    HazardType.FLOOD: ("alluvione", "esondazione", "allagamenti", "bomba d'acqua"),
    HazardType.WILDFIRE: ("incendio boschivo", "incendio di vegetazione", "Canadair"),
}
#: Le parole della ricerca mirata, una per evento e comune (*Verify*).
PAROLE_VERIFICA: dict[HazardType, tuple[str, ...]] = {
    HazardType.LANDSLIDE: ("frana",),
    HazardType.FLOOD: ("allagamenti", "alluvione"),
    HazardType.WILDFIRE: ("incendio",),
}
#: I pericoli che una pioggia rara vista dal radar può aver causato (#643).
_PERICOLI_DELLA_PIOGGIA = frozenset({HazardType.LANDSLIDE, HazardType.FLOOD})
_ROMA = ZoneInfo("Europe/Rome")
#: L'ora locale convenzionale di ogni parte del giorno, e la precisione ITALICA.
_ORA = {
    "mattina": (time(9), "T2"),
    "pomeriggio": (time(15), "T2"),
    "sera": (time(20), "T2"),
    "notte": (time(2), "T2"),
    "ignota": (time(12), "T3"),
}


async def titoli_per_pericolo(
    *, giorni: int, massimi: int, comuni_radar: int = 0
) -> dict[HazardType, list[Titolo]]:
    """I titoli di ogni pericolo, senza doppioni né copie, i più recenti per primi.

    ``comuni_radar``: quanti dei comuni dove il radar ha visto una pioggia rara
    confermata (#643) cercare per nome, per frane e allagamenti. La stampa
    nazionale non racconta l'allagamento di un paese, quella locale sì, e la
    ricerca larga la trova solo per caso.
    """
    comuni = (
        await radar_piogge_rare_repo.comuni_recenti(
            datetime.now(_ROMA) - timedelta(days=giorni), comuni_radar
        )
        if comuni_radar
        else []
    )
    out: dict[HazardType, list[Titolo]] = {}
    for hazard, parole in PAROLE.items():
        mirate = (
            [f'"{c}" {p}' for c in comuni for p in PAROLE_VERIFICA[hazard]]
            if hazard in _PERICOLI_DELLA_PIOGGIA
            else []
        )
        risposte: list[list[Titolo]] = await asyncio.gather(
            *(cerca(p, giorni=giorni) for p in (*parole, *mirate))
        )
        visti: dict[str, Titolo] = {}
        for t in (t for r in risposte for t in r):
            visti.setdefault(t.url, t)
        # Di un titolo ricopiato da più testate resta il primo uscito: le copie
        # non sono una seconda fonte (`conta_testate`) e sotto il tetto
        # toglievano il posto a eventi veri (189 titoli di alluvione su 150
        # il 20/11/2026).
        originali: dict[str, Titolo] = {}
        for t in sorted(visti.values(), key=lambda t: t.pubblicato):
            originali.setdefault(candidati_eventi_repo.chiave_titolo(t.titolo) or t.url, t)
        out[hazard] = sorted(originali.values(), key=lambda t: t.pubblicato, reverse=True)[:massimi]
    return out


def conferme(e: EventoEstratto, titoli: list[Titolo], testate: set[str]) -> list[Titolo]:
    """I titoli di altre testate che nominano un comune dell'evento, pubblicati
    fra il giorno dell'evento e due giorni dopo: la seconda fonte che la
    ricerca larga non aveva trovato."""
    comuni = [c.casefold() for c in e.comuni]
    return [
        t
        for t in titoli
        if t.testata.strip().casefold() not in testate
        and any(c in t.titolo.casefold() for c in comuni)
        and 0 <= (t.pubblicato.astimezone(_ROMA).date() - e.giorno).days <= 2
    ]


async def cerca_conferme(
    hazard: HazardType, e: EventoEstratto, fonti: list[Titolo]
) -> list[Titolo]:
    """La ricerca mirata per comune, per un evento con una testata sola."""
    testate = {t.testata.strip().casefold() for t in fonti}
    trovati: dict[str, Titolo] = {}
    for comune in e.comuni:
        for parola in PAROLE_VERIFICA[hazard]:
            for t in conferme(e, await cerca(f'"{comune}" {parola}', giorni=7), testate):
                trovati.setdefault(t.url, t)
    return list(trovati.values())


def slug(hazard: HazardType, giorno: date, comune: str, istat: str | None = None) -> str:
    """Lo slug della skill: ``AAAA-MM-GG-<pericolo>-<comune>``, con il codice
    ISTAT in coda per un comune che ha omonimi (Castro, Peglio, Samone)."""
    ascii_ = unicodedata.normalize("NFKD", comune).encode("ascii", "ignore").decode()
    nome = re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")
    coda = f"-{istat}" if istat else ""
    return f"{giorno.isoformat()}-{NOME_PERICOLO[hazard]}-{nome}{coda}"


def quando(giorno: date, parte: str) -> tuple[datetime, str]:
    ora, precisione = _ORA[parte]
    return datetime.combine(giorno, ora, tzinfo=_ROMA), precisione


def _fonti(titoli: list[Titolo]) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "testata": t.testata,
            "titolo": t.titolo,
            "url": t.url,
            "data": t.pubblicato.date().isoformat(),
        }
        for t in titoli
    )


async def _slug_libero(
    hazard: HazardType,
    salvato: candidati_eventi_repo.Salvato,
    comuni: list[str],
    esiti: Counter[str],
) -> str | None:
    """Lo slug per una verifica nuova, o ``None`` se l'evento ha già un fact
    check a mano: allora il candidato vi si collega e la riga resta com'è."""
    primo = salvato.nomi_comuni[0]
    omonimo = comuni[0] if await candidati_eventi_repo.ha_omonimi(primo) else None
    base = slug(hazard, salvato.giorno, primo, omonimo)
    nome, n = base, 1
    while True:
        if await candidati_eventi_repo.slug_di_un_altro(nome, salvato.id):
            # Un altro incidente lo stesso giorno nello stesso comune (due
            # frane su due strade) l'ha già scritto o prenotato: stesso slug
            # con un numero in coda. Anche prenotato e basta: la sua
            # registrazione si riprende al giro dopo e lo riscriverebbe.
            n += 1
            nome = f"{base}-{n}"
            continue
        if await verifiche_eventi_repo.esiste(nome):
            # Lo slug c'è già e non è di un altro candidato: è un fact check a
            # mano, con ora, punto e fonti più precisi dei titoli. Si collega
            # il candidato e la riga resta com'è.
            await candidati_eventi_repo.segna(
                salvato.id, stato="verificato", comuni=comuni, slug=nome
            )
            esiti["gia_verificato"] += 1
            return None
        return nome


async def _registra(
    hazard: HazardType, e: EventoEstratto, propri: list[Titolo], esiti: Counter[str]
) -> None:
    fonti = _fonti(propri)
    salvato = await candidati_eventi_repo.fondi(
        Candidato(
            hazard=hazard,
            giorno=e.giorno,
            parte=e.parte,
            luogo=e.luogo,
            regione=e.regione or None,
            nomi_comuni=tuple(e.comuni),
            fonti=fonti,
            innesco=e.innesco,
        )
    )
    await _verifica(hazard, salvato, esiti)


async def _verifica(
    hazard: HazardType, salvato: candidati_eventi_repo.Salvato, esiti: Counter[str]
) -> None:
    if salvato.testate < 2:
        await candidati_eventi_repo.segna(salvato.id, stato="una_testata", comuni=[], slug=None)
        esiti["una_testata"] += 1
        return
    comuni = await candidati_eventi_repo.risolvi_comuni(salvato.nomi_comuni, salvato.regione)
    if not comuni:
        await candidati_eventi_repo.segna(salvato.id, stato="comune_ignoto", comuni=[], slug=None)
        esiti["comune_ignoto"] += 1
        return

    if salvato.slug is not None and salvato.stato == "verificato":
        # Già verificato da una raccolta precedente: la misura resta quella
        # congelata allora. Rimisurarla giorni dopo leggerebbe un fondo già
        # in parte cancellato dalla retention (14 giorni) e potrebbe cambiare
        # l'esito senza che sia cambiato niente. Le nuove fonti stanno nel candidato.
        esiti["gia_verificato"] += 1
        return
    if salvato.slug is not None:
        # Prenotato da un giro interrotto prima di scrivere: si riprende da qui.
        nome = salvato.slug
    else:
        libero = await _slug_libero(hazard, salvato, comuni, esiti)
        if libero is None:
            return
        nome = libero
        await candidati_eventi_repo.prenota(salvato.id, comuni=comuni, slug=nome)
    evento_at, precisione = quando(salvato.giorno, salvato.parte)
    misura = await anticipo_repo.misura(
        comuni=comuni,
        hazard=hazard,
        evento_at=evento_at,
        tolleranza_ore=anticipo_repo.tolleranza_per(precisione),
    )
    risultato, motivo = esito(misura)
    v = VerificaEvento(
        slug=nome,
        hazard=hazard,
        esito=risultato,
        motivo=motivo,
        evento_at=evento_at,
        precisione_ora=precisione,
        luogo=salvato.luogo,
        regione=salvato.regione,
        comuni=tuple(comuni),
        fonti=salvato.fonti,
        misura=misura,
    )
    # Tutto o niente: così una riga che c'è già non è mai una nostra scrittura a
    # metà, ma un fact check fatto a mano dopo la prenotazione, e resta com'è.
    async with acquire() as conn, conn.transaction():
        scritta, luogo = await verifiche_eventi_repo.inserisci_se_manca(conn, v)
        if scritta and hazard is HazardType.LANDSLIDE and luogo is not None:
            await landslide_upsert([frana_da_verifica(v, *luogo)], conn)
        await candidati_eventi_repo.segna(
            salvato.id, stato="verificato", comuni=comuni, slug=nome, conn=conn
        )
    if not scritta:
        esiti["gia_verificato"] += 1
        return
    esiti[risultato] += 1
    log.info("raccolta_eventi.verificato", slug=nome, esito=risultato, motivo=motivo)


#: Una raccolta alla volta, fra il job e `limen collect-events` a mano: due
#: insieme scelgono lo stesso slug libero per due incidenti diversi prima che
#: l'una prenoti, e pagano due volte gli stessi batch. Il lock di sessione
#: cade da solo se il processo muore.
_UNA_ALLA_VOLTA = 347_084


#: Il ruolo della fabbrica che estrae in chat (``LLM__MODELS__EXTRACTOR``).
RUOLO_CHAT = "Extractor"


async def raccogli(
    settings: Settings, llm_factory: LlmClientFactory | None = None
) -> dict[str, Any]:
    """``llm_factory`` serve solo con ``LLM__EVENTS_EXTRACTOR=chat``; senza, la
    risolve dall'ambiente (il comando a mano)."""
    llm = settings.llm
    if llm.events_extractor == "chat":
        if llm_factory is None:
            from limen.agents.llm_factory.resolver import resolve_llm_factory

            llm_factory = resolve_llm_factory(settings)
        client = llm_factory.create(RUOLO_CHAT)
        return await _una_alla_volta(lambda: _raccolta_chat(settings, client))
    modello = llm.models.eventi.strip()
    # Vuota conta come assente, come per il revisore di fedeltà.
    if "eventi" not in llm.models.model_fields_set or not modello:
        return {"status": "skipped", "reason": "LLM__MODELS__EVENTI non dichiarato"}
    # Va solo a Claude, fuori dal resolver: nel profilo solo locale non parte (#878).
    if llm.local_only:
        return {"status": "skipped", "reason": "LLM__LOCAL_ONLY=true", "model": modello}
    return await _una_alla_volta(lambda: _raccolta(settings, modello))


async def _una_alla_volta(
    raccolta: Callable[[], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    async with connessione_dedicata() as conn:
        if not await conn.fetchval("SELECT pg_try_advisory_lock($1)", _UNA_ALLA_VOLTA):
            return {"status": "skipped", "reason": "un'altra raccolta è in corso"}
        try:
            return await raccolta()
        finally:
            await conn.execute("SELECT pg_advisory_unlock($1)", _UNA_ALLA_VOLTA)


async def _riprendi_interrotte(esiti: Counter[str]) -> dict[str, int]:
    # Prima le registrazioni interrotte, e prima del budget: non chiamano il
    # modello, e i loro titoli possono essere già usciti dalla finestra delle
    # notizie. Rimandate al mese dopo, la ritenzione avrebbe già tolto le
    # valutazioni e la misura diventerebbe «non verificabile».
    for h, salvato in await candidati_eventi_repo.in_sospeso():
        await _verifica(h, salvato, esiti)
    return dict(esiti)


async def _titoli(settings: Settings) -> dict[HazardType, list[Titolo]]:
    llm = settings.llm
    return await titoli_per_pericolo(
        giorni=llm.eventi_giorni,
        massimi=llm.eventi_titoli_massimi,
        comuni_radar=llm.eventi_comuni_radar,
    )


async def _raccolta_chat(settings: Settings, client: ChatClient) -> dict[str, Any]:
    """L'estrazione sul ruolo ``Extractor`` della fabbrica: ogni chiamata passa
    dal client del gateway, che controlla il tetto prima e scrive ``spesa_llm``
    dopo; ``LLM__LOCAL_ONLY`` lo applica il resolver. Un pericolo che il modello
    non estrae resta senza eventi, come un batch scaduto."""
    esiti: Counter[str] = Counter()
    await _riprendi_interrotte(esiti)
    titoli = await _titoli(settings)
    estrattore = EstrattoreEventiChat(client)
    estratti = await estrattore.extract(titoli)
    modello = str(getattr(client, "model", RUOLO_CHAT))
    return await _conferma_e_registra(
        titoli, estratti, estrattore.confirm, esiti, modello=modello, estrattore="chat"
    )


async def _raccolta(settings: Settings, modello: str) -> dict[str, Any]:
    llm = settings.llm
    esiti: Counter[str] = Counter()
    ripresi = await _riprendi_interrotte(esiti)
    chiave = settings.anthropic_api_key
    if chiave is None or not chiave.get_secret_value().strip():
        return {
            "status": "skipped",
            "reason": "ANTHROPIC_API_KEY assente",
            "model": modello,
            "ripresi": ripresi,
        }
    if modello not in llm.anthropic_prezzi_usd_mtok:
        log.warning("llm.prezzo_sconosciuto", model=modello)
        return {
            "status": "skipped",
            "reason": "prezzo del modello sconosciuto",
            "model": modello,
            "ripresi": ripresi,
        }
    try:
        await budget.verifica(modello)
    except budget.BudgetSuperatoError as exc:
        return {"status": "skipped", "reason": str(exc), "model": modello, "ripresi": ripresi}
    titoli = await _titoli(settings)
    estrattore = EstrattoreEventi(
        api_key=chiave, model=modello, max_wait_s=llm.eventi_attesa_massima_minuti * 60
    )
    estratti = await estrattore.extract(titoli)
    registrati = 0

    async def registra_consumi() -> None:
        nonlocal registrati
        for c in estrattore.usage[registrati:]:
            await budget.registra(
                origine=JOB_RACCOLTA_EVENTI,
                riferimento=c.batch_id,
                modello=modello,
                input_tokens=c.input_tokens,
                output_tokens=c.output_tokens,
                batch=True,
            )
        registrati = len(estrattore.usage)

    await registra_consumi()

    async def conferma(
        casi: list[tuple[HazardType, EventoEstratto, list[Titolo]]],
    ) -> list[list[int]]:
        # L'estrazione può aver finito il tetto, o un altro job durante la sua
        # attesa: allora i candidati restano a una testata, senza comprare conferme.
        try:
            await budget.verifica(modello)
        except budget.BudgetSuperatoError:
            await estrattore.confirm([])
            await registra_consumi()
            return [[] for _ in casi]
        confermati = await estrattore.confirm(casi)
        await registra_consumi()
        return confermati

    return await _conferma_e_registra(titoli, estratti, conferma, esiti, modello=modello)


async def _conferma_e_registra(
    titoli: dict[HazardType, list[Titolo]],
    estratti: dict[HazardType, list[EventoEstratto]],
    conferma: Callable[
        [list[tuple[HazardType, EventoEstratto, list[Titolo]]]], Awaitable[list[list[int]]]
    ],
    esiti: Counter[str],
    *,
    modello: str,
    estrattore: str | None = None,
) -> dict[str, Any]:
    casi = [(h, e, [titoli[h][i] for i in e.titoli]) for h, ev in estratti.items() for e in ev]
    # Una testata sola: ricerca mirata per comune, e il modello dice quali dei
    # titoli trovati raccontano proprio quell'evento — un «lavori contro la
    # frana» nello stesso comune non è una seconda fonte.
    da_confermare: list[tuple[int, list[Titolo]]] = []
    for k, (h, e, propri) in enumerate(casi):
        if candidati_eventi_repo.conta_testate(_fonti(propri)) < 2:
            trovati = await cerca_conferme(h, e, propri)
            if trovati:
                da_confermare.append((k, trovati))
    confermati = await conferma([(casi[k][0], casi[k][1], trovati) for k, trovati in da_confermare])
    for (k, trovati), scelti in zip(da_confermare, confermati, strict=True):
        casi[k][2].extend(trovati[j] for j in scelti)

    for h, e, propri in casi:
        # Un evento che non si riesce a misurare non ferma gli altri: resta
        # prenotato col suo slug, e il prossimo giro che lo ritrova lo riprende.
        try:
            await _registra(h, e, propri, esiti)
        except (TimeoutError, OSError, asyncpg.PostgresError) as exc:
            esiti["rinviati"] += 1
            log.warning(
                "raccolta_eventi.rinviato",
                luogo=e.luogo,
                hazard=h.value,
                error=str(exc)[:200],
                error_type=type(exc).__name__,
            )
    out: dict[str, Any] = {
        "titoli": {h.value: len(t) for h, t in titoli.items()},
        "estratti": {h.value: len(e) for h, e in estratti.items()},
        **esiti,
    }
    if estrattore is not None:
        out["estrattore"] = estrattore
    log.info("job.raccolta_eventi.summary", model=modello, **out)
    return out


async def run_raccolta_eventi(deps: LabAgentsDependencies) -> dict[str, Any]:
    return await raccogli(deps.settings, deps.llm_factory)
