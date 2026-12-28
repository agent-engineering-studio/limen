"""La raccolta degli eventi dalla stampa (#347): le parti senza rete né DB."""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
import respx

from limen.agents.chat_agents.estrattore_eventi import (
    EstrattoreEventi,
    EventoEstratto,
)
from limen.api.jobs.raccolta_eventi import conferme, quando, raccogli, slug
from limen.config.settings import LLMSettings, Settings
from limen.core.models.hazard import HazardType
from limen.core.verifiche.esito import esito
from limen.data.repos.candidati_eventi_repo import aoi_della_regione, conta_testate
from limen.integrations.notizie.google_news import Titolo, leggi_rss

RSS = """<?xml version="1.0"?><rss><channel>
<item><title>Frana sulla SS106 a Melito - Gazzetta del Sud</title>
<link>https://news.google.com/a</link><pubDate>Fri, 10 Oct 2026 08:00:00 GMT</pubDate>
<source url="https://gazzettadelsud.it">Gazzetta del Sud</source></item>
<item><title>Senza testata</title><link>https://x</link>
<pubDate>Fri, 10 Oct 2026 08:00:00 GMT</pubDate></item>
</channel></rss>"""


async def _nessuna_spesa_openai(_modelli: object) -> Decimal:
    return Decimal(0)


def _lock(libero: bool) -> Any:
    """Una connessione finta il cui lock della raccolta è libero o già preso."""
    from contextlib import asynccontextmanager

    class _Conn:
        async def fetchval(self, *a: object) -> bool:
            return libero

        async def execute(self, *a: object) -> None:
            return None

    @asynccontextmanager
    async def acquire() -> Any:
        yield _Conn()

    return acquire


def _evento(**kw: object) -> EventoEstratto:
    base: dict[str, object] = {
        "giorno": date(2026, 10, 28),
        "parte": "ignota",
        "luogo": "ex SS 303 a Lacedonia",
        "comuni": ["Lacedonia"],
        "regione": "Campania",
        "titoli": [0],
    }
    return EventoEstratto.model_validate(base | kw)


def test_il_titolo_perde_la_testata_in_coda_e_senza_testata_si_salta() -> None:
    titoli = leggi_rss(RSS)
    assert [(t.titolo, t.testata) for t in titoli] == [
        ("Frana sulla SS106 a Melito", "Gazzetta del Sud")
    ]
    assert titoli[0].pubblicato == datetime(2026, 10, 10, 8, tzinfo=UTC)


def test_due_titoli_dello_stesso_giornale_sono_una_testata() -> None:
    fonti = ({"testata": "Ulisse online"}, {"testata": "ulisse online "}, {"testata": "ANSA"})
    assert conta_testate(fonti) == 2


def test_un_titolo_ricopiato_non_e_una_seconda_testata() -> None:
    originale = {
        "testata": "Quotidiano Di Puglia",
        "titolo": "Allagamenti a Taranto: chiusa la SS7",
    }
    copia = {"testata": "Zazoom Social News", "titolo": "Allagamenti a Taranto | chiusa la SS7"}
    assert conta_testate((originale, copia)) == 1
    # Chi ha copiato resta la stessa voce anche con un secondo titolo, in
    # qualunque ordine arrivino le fonti.
    altra = {"testata": "Zazoom Social News", "titolo": "Taranto sott'acqua"}
    assert conta_testate((altra, copia, originale)) == 1
    assert conta_testate((originale, copia, altra)) == 1
    indipendente = {"testata": "ANSA", "titolo": "Maltempo, Taranto allagata"}
    assert conta_testate((originale, copia, indipendente)) == 2


async def test_delle_copie_resta_il_primo_titolo_uscito(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.api.jobs import raccolta_eventi as job

    ora = datetime(2026, 11, 20, 8, tzinfo=UTC)
    primo = Titolo("Frana a Melito: chiusa la SS106", "Gazzetta del Sud", "https://x/1", ora)
    copia = Titolo(
        "Frana a Melito | chiusa la SS106", "Zazoom", "https://x/2", ora + timedelta(hours=1)
    )
    altro = Titolo("Smottamento a Scilla", "ANSA", "https://x/3", ora + timedelta(hours=2))

    async def cerca(parola: str, *, giorni: int) -> list[Titolo]:
        return [copia, primo, altro]

    monkeypatch.setattr(job, "cerca", cerca)
    titoli = await job.titoli_per_pericolo(giorni=3, massimi=10)
    assert titoli[HazardType.LANDSLIDE] == [altro, primo]


@pytest.mark.parametrize(
    ("regione", "aoi"),
    [
        ("Valle d'Aosta", "it-valle-d-aosta"),
        ("Trentino-Alto Adige", "it-trentino-alto-adige"),
        ("Emilia-Romagna", "it-emilia-romagna"),
        ("", None),
    ],
)
def test_la_regione_diventa_l_aoi(regione: str, aoi: str | None) -> None:
    assert aoi_della_regione(regione) == aoi


def test_slug_e_ora_come_la_skill() -> None:
    giorno = date(2026, 10, 28)
    assert (
        slug(HazardType.LANDSLIDE, giorno, "Vietri sul Mare") == "2026-10-28-frana-vietri-sul-mare"
    )
    # Un comune con omonimi porta il codice ISTAT: Castro (BG) e Castro (LE)
    # lo stesso giorno sono due verifiche, non una.
    assert (
        slug(HazardType.LANDSLIDE, giorno, "Castro", "075017") == "2026-10-28-frana-castro-075017"
    )
    t, precisione = quando(giorno, "sera")
    assert (t.hour, t.utcoffset().total_seconds(), precisione) == (20, 3600, "T2")
    assert quando(giorno, "ignota")[1] == "T3"


def test_la_conferma_viene_da_un_altra_testata_sullo_stesso_comune_e_giorni() -> None:
    def t(testata: str, titolo: str, giorno: int) -> Titolo:
        return Titolo(
            titolo, testata, f"u-{testata}-{giorno}", datetime(2026, 10, giorno, 9, tzinfo=UTC)
        )

    titoli = [
        t("Orticalab", "Frana a Lacedonia", 28),
        t("Il Mattino", "Lacedonia, strada chiusa per frana", 29),
        t("Il Mattino", "Frana ad Ariano", 29),
        t("Irpinia News", "Lacedonia: la frana di un anno fa", 20),
    ]
    trovati = conferme(_evento(), titoli, {"orticalab"})
    assert [x.testata for x in trovati] == ["Il Mattino"]


def _misura(**kw: object) -> dict[str, object]:
    base: dict[str, object] = {
        "evento": "2026-10-10T10:00:00+00:00",
        "storico_dal": "2026-09-25T02:00:00+00:00",
        "celle": 40,
        "anticipo_ore_moderato": None,
        "anticipo_ore_alto": None,
        "classe_prevista_max": None,
        "fondo_classe_max": None,
        "corse": [],
        "adesso_classe_max": None,
        "adesso_primo_moderato": None,
        "adesso_non_misurato": 0,
    }
    return base | kw


def test_esito_come_il_paragrafo_5_della_skill() -> None:
    assert esito(_misura(storico_dal="2026-10-12T00:00:00+00:00"))[0] == "non_verificabile"
    # La partizione più vecchia rimasta è dopo l'inizio del fondo (10 giorni
    # prima): la retention l'ha in parte cancellato, e un fondo a metà gonfia
    # gli anticipi.
    assert esito(_misura(partizioni_dal="2026-10-03")) == (
        "non_verificabile",
        "il fondo dei giorni prima non è più nello storico",
    )
    # Le previsioni `+24h` partono da poco (si scrivono solo da Moderato), ma
    # le partizioni coprono il fondo: si classifica.
    assert (
        esito(_misura(storico_dal="2026-10-08T00:00:00+00:00", partizioni_dal="2026-09-20"))[0]
        == "mancata"
    )
    assert esito(_misura(celle=0))[0] == "non_verificabile"
    # Job fermi nei giorni prima: non valutato, non mancato.
    assert esito(_misura(pericolo_valutato=False))[0] == "non_verificabile"
    assert esito(_misura(pericolo_valutato=True))[0] == "mancata"
    assert esito(_misura(fondo_valutato=False)) == (
        "non_verificabile",
        "il fondo dei giorni prima non è stato valutato",
    )

    def corsa(ore_prima: int, classe: str) -> dict[str, str]:
        evento = datetime(2026, 10, 10, 10, tzinfo=UTC)
        return {"run_at": (evento - timedelta(hours=ore_prima)).isoformat(), "classe": classe}

    previsto = _misura(classe_prevista_max="Moderate", corse=[corsa(40, "Moderate")])
    assert esito(previsto)[0] == "anticipata"
    # Melito: Moderato previsto 71 h prima, ma Moderato era anche il fondo.
    melito = _misura(fondo_classe_max="Moderate", corse=[corsa(71, "Moderate")])
    assert esito(melito)[0] == "mancata"
    alto = melito | {"corse": [corsa(71, "Moderate"), corsa(20, "High")]}
    assert esito(alto) == ("anticipata", "High previsto 20 h prima, sopra un fondo Moderate")
    assert esito(_misura(corse=[corsa(3, "Moderate")]))[0] == "mancata"
    # Fondo Alto: l'Alto di 72 h prima è il fondo; il Molto alto arriva 2 h prima.
    tardi = _misura(fondo_classe_max="High", corse=[corsa(72, "High"), corsa(2, "VeryHigh")])
    assert esito(tardi)[0] == "mancata"
    sweep = _misura(adesso_classe_max="High", adesso_primo_moderato="2026-10-10T06:00:00+00:00")
    assert esito(sweep)[0] == "contemporanea"
    # Worker fermo dal 13 al 19/11/2026: nessuna corsa previsionale puntava
    # all'evento, e il vuoto non è una previsione calma. Lo sweep salito
    # prima resta contemporanea.
    assert esito(_misura(previsione_valutata=False)) == (
        "non_verificabile",
        "nessuna corsa previsionale riuscita puntava all'evento",
    )
    assert esito(_misura(previsione_valutata=True))[0] == "mancata"
    assert esito(sweep | {"previsione_valutata": False})[0] == "contemporanea"


async def test_l_innesco_arriva_al_candidato(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos.candidati_eventi_repo import Candidato, Salvato

    visti: list[Candidato] = []

    async def fondi(c: Candidato) -> Salvato:
        visti.append(c)
        return Salvato(
            id=1,
            fonti=({"testata": "A"},),
            testate=1,
            slug=None,
            stato="una_testata",
            giorno=c.giorno,
            parte=c.parte,
            luogo=c.luogo,
            regione=c.regione,
            nomi_comuni=c.nomi_comuni,
        )

    async def segna(*a: object, **k: object) -> None:
        return None

    monkeypatch.setattr(job.candidati_eventi_repo, "fondi", fondi)
    monkeypatch.setattr(job.candidati_eventi_repo, "segna", segna)
    evento = _evento().model_copy(update={"innesco": "sisma"})
    await job._registra(HazardType.LANDSLIDE, evento, [], Counter())
    assert visti[0].innesco == "sisma"


async def test_senza_modello_o_chiave_la_raccolta_non_parte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import raccolta_eventi as job

    async def nessuno() -> list[object]:
        return []

    monkeypatch.setattr(job, "connessione_dedicata", _lock(True))
    monkeypatch.setattr(job.candidati_eventi_repo, "in_sospeso", nessuno)

    # `_env_file=None`: il .env di una macchina con LLM__MODELS__EVENTI
    # dichiarato farebbe partire una raccolta vera dal test.
    def impostazioni(**llm: object) -> Settings:
        return cast(Any, Settings)(_env_file=None, llm=LLMSettings(**llm), anthropic_api_key=None)

    assert (await raccogli(impostazioni()))["status"] == "skipped"
    senza_chiave = await raccogli(impostazioni(models={"eventi": "claude-sonnet-5-5"}))
    assert senza_chiave["reason"] == "ANTHROPIC_API_KEY assente"


def test_un_buco_del_dato_non_cancella_le_ore_misurate() -> None:
    buco = _misura(adesso_non_misurato=3)
    assert esito(buco)[0] == "non_verificabile"
    salita = buco | {
        "adesso_misurato": 20,
        "adesso_classe_max": "High",
        "adesso_primo_moderato": "2026-10-10T06:00:00+00:00",
    }
    assert esito(salita)[0] == "contemporanea"


@asynccontextmanager
async def _connessione_finta() -> AsyncIterator[Any]:
    yield SimpleNamespace(transaction=lambda: nullcontext())


async def test_un_fact_check_a_mano_non_si_sovrascrive(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos.candidati_eventi_repo import Salvato

    segnati: list[dict[str, object]] = []

    async def fondi(c: object) -> Salvato:
        return Salvato(
            id=7,
            fonti=({"testata": "A"}, {"testata": "B"}),
            testate=2,
            slug=None,
            stato="una_testata",
            giorno=date(2026, 10, 28),
            parte="ignota",
            luogo="Lacedonia",
            regione="Campania",
            nomi_comuni=("Lacedonia",),
        )

    async def risolvi(nomi: object, regione: object) -> list[str]:
        return ["064041"]

    async def esiste(slug: str) -> bool:
        return True

    async def segna(id_: int, **kw: object) -> None:
        segnati.append(kw)

    async def vietato(*a: object, **kw: object) -> None:
        raise AssertionError("la riga a mano non va riscritta né rimisurata")

    monkeypatch.setattr(job.candidati_eventi_repo, "fondi", fondi)
    monkeypatch.setattr(job.candidati_eventi_repo, "risolvi_comuni", risolvi)
    monkeypatch.setattr(job.candidati_eventi_repo, "segna", segna)

    async def senza_omonimi(*a: object) -> bool:
        return False

    monkeypatch.setattr(job.candidati_eventi_repo, "ha_omonimi", senza_omonimi)
    monkeypatch.setattr(job.candidati_eventi_repo, "slug_di_un_altro", senza_omonimi)
    monkeypatch.setattr(job.verifiche_eventi_repo, "esiste", esiste)
    monkeypatch.setattr(job.verifiche_eventi_repo, "inserisci_se_manca", vietato)
    monkeypatch.setattr(job.anticipo_repo, "misura", vietato)
    esiti: Counter[str] = Counter()
    await job._registra(HazardType.LANDSLIDE, _evento(), [], esiti)
    assert esiti == Counter({"gia_verificato": 1})
    assert segnati == [
        {"stato": "verificato", "comuni": ["064041"], "slug": "2026-10-28-frana-lacedonia"}
    ]


async def test_oltre_il_budget_la_raccolta_non_parte_ma_le_interrotte_si_riprendono(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from decimal import Decimal

    from limen.api.jobs import raccolta_eventi as job

    async def spesa() -> Decimal:
        return Decimal("10.5")

    async def vietato(**kw: object) -> object:
        raise AssertionError("oltre il budget non si cerca né si chiama Claude")

    async def interrotte() -> list[tuple[HazardType, str]]:
        return [(HazardType.LANDSLIDE, "salvato")]

    ripresi: list[object] = []

    async def verifica(h: object, salvato: object, esiti: Counter[str]) -> None:
        ripresi.append(salvato)
        esiti["verificato"] += 1

    monkeypatch.setattr(job, "connessione_dedicata", _lock(True))
    monkeypatch.setattr(job.candidati_eventi_repo, "in_sospeso", interrotte)
    monkeypatch.setattr(job, "_verifica", verifica)
    monkeypatch.setattr(job.budget, "spesa_del_mese", spesa)
    monkeypatch.setattr(job, "titoli_per_pericolo", vietato)
    impostazioni = cast(Any, Settings)(
        _env_file=None,
        llm=LLMSettings(models={"eventi": "claude-sonnet-5-5"}, anthropic_budget_mensile_usd=10),
        anthropic_api_key="sk-prova",
    )
    monkeypatch.setattr(job.budget, "get_settings", lambda: impostazioni)
    out = await raccogli(impostazioni)
    assert "tetto mensile" in out["reason"]
    assert ripresi == ["salvato"]
    assert out["ripresi"] == {"verificato": 1}


async def test_un_evento_gia_verificato_non_si_rimisura(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos.candidati_eventi_repo import Salvato

    async def fondi(c: object) -> Salvato:
        return Salvato(
            id=7,
            fonti=({"testata": "A"}, {"testata": "B"}),
            testate=2,
            slug="2026-10-28-frana-lacedonia",
            stato="verificato",
            giorno=date(2026, 10, 28),
            parte="ignota",
            luogo="Lacedonia",
            regione="Campania",
            nomi_comuni=("Lacedonia",),
        )

    async def risolvi(nomi: object, regione: object) -> list[str]:
        return ["064041"]

    async def vietato(*a: object, **kw: object) -> None:
        raise AssertionError("la misura congelata non si rifà")

    monkeypatch.setattr(job.candidati_eventi_repo, "fondi", fondi)
    monkeypatch.setattr(job.candidati_eventi_repo, "risolvi_comuni", risolvi)
    monkeypatch.setattr(job.anticipo_repo, "misura", vietato)
    monkeypatch.setattr(job.verifiche_eventi_repo, "inserisci_se_manca", vietato)
    esiti: Counter[str] = Counter()
    await job._registra(HazardType.LANDSLIDE, _evento(), [], esiti)
    assert esiti == Counter({"gia_verificato": 1})


async def test_un_secondo_incidente_lo_stesso_giorno_ha_il_suo_slug(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos.candidati_eventi_repo import Salvato

    scritte: list[str] = []

    async def fondi(c: object) -> Salvato:
        return Salvato(
            id=8,
            fonti=({"testata": "A"}, {"testata": "B"}),
            testate=2,
            slug=None,
            stato="una_testata",
            giorno=date(2026, 10, 28),
            parte="ignota",
            luogo="via Roma a Lacedonia",
            regione="Campania",
            nomi_comuni=("Lacedonia",),
        )

    async def risolvi(nomi: object, regione: object) -> list[str]:
        return ["064041"]

    async def no(*a: object) -> bool:
        return False

    async def esiste(slug: str) -> bool:
        return slug == "2026-10-28-frana-lacedonia"

    async def di_un_altro(slug: str, id_: int) -> bool:
        return slug == "2026-10-28-frana-lacedonia"

    async def misura(**kw: object) -> dict[str, object]:
        return _misura()

    async def inserisci(conn: object, v: Any) -> tuple[bool, None]:
        scritte.append(v.slug)
        return True, None

    async def niente(*a: object, **kw: object) -> None:
        return None

    monkeypatch.setattr(job.candidati_eventi_repo, "fondi", fondi)
    monkeypatch.setattr(job.candidati_eventi_repo, "risolvi_comuni", risolvi)
    monkeypatch.setattr(job.candidati_eventi_repo, "ha_omonimi", no)
    monkeypatch.setattr(job.candidati_eventi_repo, "slug_di_un_altro", di_un_altro)
    monkeypatch.setattr(job.candidati_eventi_repo, "segna", niente)
    monkeypatch.setattr(job.candidati_eventi_repo, "prenota", niente)
    monkeypatch.setattr(job.verifiche_eventi_repo, "esiste", esiste)
    monkeypatch.setattr(job.verifiche_eventi_repo, "inserisci_se_manca", inserisci)
    monkeypatch.setattr(job, "acquire", _connessione_finta)
    monkeypatch.setattr(job.anticipo_repo, "misura", misura)
    esiti: Counter[str] = Counter()
    await job._registra(HazardType.LANDSLIDE, _evento(), [], esiti)
    assert scritte == ["2026-10-28-frana-lacedonia-2"]

    # Prenotato da un altro candidato ma non ancora scritto: occupato lo stesso.
    async def nessuna(slug: str) -> bool:
        return False

    monkeypatch.setattr(job.verifiche_eventi_repo, "esiste", nessuna)
    scritte.clear()
    await job._registra(HazardType.LANDSLIDE, _evento(), [], esiti)
    assert scritte == ["2026-10-28-frana-lacedonia-2"]


async def test_se_l_estrazione_finisce_il_tetto_la_conferma_non_parte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace
    from decimal import Decimal

    from limen.agents.chat_agents.estrattore_eventi import Consumo
    from limen.api.jobs import raccolta_eventi as job

    titolo = Titolo(
        "Frana a Lacedonia", "Ottopagine", "https://x/1", datetime(2026, 10, 28, tzinfo=UTC)
    )
    spesa = {"usd": Decimal("9")}
    registrati: list[str] = []
    richieste_di_conferma: list[int] = []

    async def spesa_del_mese() -> Decimal:
        return spesa["usd"]

    async def registra(**kw: Any) -> Decimal:
        registrati.append(kw["riferimento"])
        spesa["usd"] += Decimal("2")
        return Decimal("2")

    async def titoli_per_pericolo(**kw: object) -> dict[HazardType, list[Titolo]]:
        return {HazardType.LANDSLIDE: [titolo]}

    async def estrai(self: Any, titoli: object) -> dict[HazardType, list[EventoEstratto]]:
        self.usage.append(Consumo("estrazione", 1000, 100))
        return {HazardType.LANDSLIDE: [_evento()]}

    async def conferma(self: Any, casi: list[object]) -> list[list[int]]:
        richieste_di_conferma.append(len(casi))
        return [[] for _ in casi]

    async def cerca_conferme(*a: object) -> list[Titolo]:
        return [replace(titolo, testata="Il Mattino", url="https://x/2")]

    async def registra_evento(*a: object) -> None:
        return None

    ripresi: list[int] = []

    async def in_sospeso() -> list[tuple[HazardType, Any]]:
        return [(HazardType.LANDSLIDE, SimpleNamespace(id=42))]

    async def verifica(h: object, salvato: Any, esiti: object) -> None:
        ripresi.append(salvato.id)

    monkeypatch.setattr(job, "_verifica", verifica)

    impostazioni = cast(Any, Settings)(
        _env_file=None,
        llm=LLMSettings(models={"eventi": "claude-sonnet-5-5"}, anthropic_budget_mensile_usd=10),
        anthropic_api_key="sk-prova",
    )
    monkeypatch.setattr(job.budget, "get_settings", lambda: impostazioni)
    monkeypatch.setattr(job.budget, "spesa_del_mese", spesa_del_mese)
    monkeypatch.setattr(job.budget, "registra", registra)
    monkeypatch.setattr(job, "titoli_per_pericolo", titoli_per_pericolo)
    monkeypatch.setattr(job, "cerca_conferme", cerca_conferme)
    monkeypatch.setattr(job, "_registra", registra_evento)
    monkeypatch.setattr(EstrattoreEventi, "extract", estrai)
    monkeypatch.setattr(EstrattoreEventi, "confirm", conferma)
    monkeypatch.setattr(job, "connessione_dedicata", _lock(True))
    monkeypatch.setattr(job.candidati_eventi_repo, "in_sospeso", in_sospeso)

    await raccogli(impostazioni)
    # L'estrazione è registrata prima di decidere, e la conferma parte vuota.
    assert registrati == ["estrazione"]
    assert richieste_di_conferma == [0]
    # La registrazione interrotta di un giro prima si riprende comunque.
    assert ripresi == [42]


def test_l_anticipo_minimo_si_confronta_prima_di_arrotondare() -> None:
    evento = datetime(2026, 10, 10, 10, tzinfo=UTC)
    # 5 h 40': arrotondate sarebbero 6, il minimo.
    corsa = {"run_at": (evento - timedelta(hours=5, minutes=40)).isoformat(), "classe": "High"}
    assert esito(_misura(classe_prevista_max="High", corse=[corsa]))[0] != "anticipata"


def test_le_regioni_ammesse_sono_le_aoi_regionali() -> None:
    import json
    from importlib import resources

    from limen.agents.chat_agents.estrattore_eventi import REGIONI

    seme = json.loads(
        resources.files("limen.data.seed").joinpath("italy_regions_aoi.geojson").read_text()
    )
    aoi = {f["properties"]["id"] for f in seme["features"]}
    assert {aoi_della_regione(r) for r in REGIONI} == aoi


async def test_una_registrazione_interrotta_si_riprende_con_lo_stesso_slug(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos.candidati_eventi_repo import Salvato

    # Il giro prima ha prenotato lo slug ed è caduto prima di scrivere.
    scritte: list[str] = []
    frane: list[object] = []
    segnati: list[dict[str, object]] = []

    async def fondi(c: object) -> Salvato:
        return Salvato(
            id=9,
            fonti=({"testata": "A"}, {"testata": "B"}),
            testate=2,
            slug="2026-10-28-frana-lacedonia",
            stato="una_testata",
            giorno=date(2026, 10, 28),
            parte="ignota",
            luogo="Lacedonia",
            regione="Campania",
            nomi_comuni=("Lacedonia",),
        )

    async def risolvi(nomi: object, regione: object) -> list[str]:
        return ["064041"]

    async def vietato(*a: object, **kw: object) -> None:
        raise AssertionError("lo slug prenotato non si ricerca")

    async def misura(**kw: object) -> dict[str, object]:
        return _misura()

    async def inserisci(conn: object, v: Any) -> tuple[bool, tuple[object, str]]:
        scritte.append(v.slug)
        return True, (object(), "P10")

    async def landslide(righe: list[object], conn: object) -> None:
        frane.extend(righe)

    async def segna(id_: int, **kw: object) -> None:
        segnati.append(kw)

    monkeypatch.setattr(job.candidati_eventi_repo, "fondi", fondi)
    monkeypatch.setattr(job.candidati_eventi_repo, "risolvi_comuni", risolvi)
    monkeypatch.setattr(job.candidati_eventi_repo, "segna", segna)
    monkeypatch.setattr(job.candidati_eventi_repo, "prenota", vietato)
    monkeypatch.setattr(job.verifiche_eventi_repo, "esiste", vietato)
    monkeypatch.setattr(job.verifiche_eventi_repo, "inserisci_se_manca", inserisci)
    monkeypatch.setattr(job, "acquire", _connessione_finta)
    monkeypatch.setattr(job.anticipo_repo, "misura", misura)
    monkeypatch.setattr(job, "landslide_upsert", landslide)
    monkeypatch.setattr(job, "frana_da_verifica", lambda v, *a: v.slug)
    esiti: Counter[str] = Counter()
    await job._registra(HazardType.LANDSLIDE, _evento(), [], esiti)
    assert scritte == ["2026-10-28-frana-lacedonia"]
    assert frane == ["2026-10-28-frana-lacedonia"]
    assert segnati[-1]["stato"] == "verificato"


async def test_due_raccolte_insieme_la_seconda_non_parte(monkeypatch: pytest.MonkeyPatch) -> None:
    from decimal import Decimal

    from limen.api.jobs import raccolta_eventi as job

    async def spesa() -> Decimal:
        return Decimal("0")

    async def vietato(**kw: object) -> object:
        raise AssertionError("con un'altra raccolta in corso non si cerca né si paga")

    impostazioni = cast(Any, Settings)(
        _env_file=None,
        llm=LLMSettings(models={"eventi": "claude-sonnet-5-5"}, anthropic_budget_mensile_usd=10),
        anthropic_api_key="sk-prova",
    )
    monkeypatch.setattr(job.budget, "get_settings", lambda: impostazioni)
    monkeypatch.setattr(job.budget, "spesa_del_mese", spesa)
    monkeypatch.setattr(job, "titoli_per_pericolo", vietato)
    monkeypatch.setattr(job, "connessione_dedicata", _lock(False))
    out = await raccogli(impostazioni)
    assert out == {"status": "skipped", "reason": "un'altra raccolta è in corso"}


async def test_un_evento_che_va_in_timeout_non_ferma_gli_altri(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Il 13/11/2026 la misura dell'ottavo evento è andata in timeout e la
    # raccolta si è fermata lì: gli eventi dopo non sono stati verificati.
    from decimal import Decimal

    from limen.api.jobs import raccolta_eventi as job

    titolo = Titolo(
        "Frana a Lacedonia", "Ottopagine", "https://x/1", datetime(2026, 10, 28, tzinfo=UTC)
    )

    async def zero() -> Decimal:
        return Decimal("0")

    async def registra(**kw: Any) -> Decimal:
        return Decimal("0")

    async def titoli_per_pericolo(**kw: object) -> dict[HazardType, list[Titolo]]:
        return {HazardType.LANDSLIDE: [titolo]}

    async def estrai(self: Any, titoli: object) -> dict[HazardType, list[EventoEstratto]]:
        return {HazardType.LANDSLIDE: [_evento(luogo="primo"), _evento(luogo="secondo")]}

    async def conferma(self: Any, casi: list[object]) -> list[list[int]]:
        return [[] for _ in casi]

    async def cerca_conferme(*a: object) -> list[Titolo]:
        return []

    registrati: list[str] = []

    async def registra_evento(h: object, e: EventoEstratto, *a: object) -> None:
        if e.luogo == "primo":
            raise TimeoutError
        registrati.append(e.luogo)

    async def in_sospeso() -> list[tuple[HazardType, Any]]:
        return []

    impostazioni = cast(Any, Settings)(
        _env_file=None,
        llm=LLMSettings(models={"eventi": "claude-sonnet-5-5"}, anthropic_budget_mensile_usd=10),
        anthropic_api_key="sk-prova",
    )
    monkeypatch.setattr(job.budget, "get_settings", lambda: impostazioni)
    monkeypatch.setattr(job.budget, "spesa_del_mese", zero)
    monkeypatch.setattr(job.budget, "registra", registra)
    monkeypatch.setattr(job, "titoli_per_pericolo", titoli_per_pericolo)
    monkeypatch.setattr(job, "cerca_conferme", cerca_conferme)
    monkeypatch.setattr(job, "_registra", registra_evento)
    monkeypatch.setattr(EstrattoreEventi, "extract", estrai)
    monkeypatch.setattr(EstrattoreEventi, "confirm", conferma)
    monkeypatch.setattr(job, "connessione_dedicata", _lock(True))
    monkeypatch.setattr(job.candidati_eventi_repo, "in_sospeso", in_sospeso)

    esito_raccolta = await raccogli(impostazioni)
    assert registrati == ["secondo"]
    assert esito_raccolta["rinviati"] == 1


async def test_i_comuni_della_pioggia_rara_si_cercano_per_nome(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#643: dove il radar ha visto una pioggia rara confermata, una ricerca
    mirata per frane e allagamenti; per gli incendi no."""
    from limen.api.jobs import raccolta_eventi as job

    chieste: list[str] = []

    async def cerca(q: str, *, giorni: int) -> list[Titolo]:
        chieste.append(q)
        return []

    async def comuni_recenti(_dal: Any, massimi: int) -> list[str]:
        assert massimi == 2
        return ["Melito di Porto Salvo"]

    monkeypatch.setattr(job, "cerca", cerca)
    monkeypatch.setattr(job.radar_piogge_rare_repo, "comuni_recenti", comuni_recenti)
    await job.titoli_per_pericolo(giorni=3, massimi=10, comuni_radar=2)
    mirate = [q for q in chieste if q.startswith('"Melito')]
    assert mirate == [
        '"Melito di Porto Salvo" frana',
        '"Melito di Porto Salvo" allagamenti',
        '"Melito di Porto Salvo" alluvione',
    ]


async def test_senza_comuni_radar_il_database_non_si_tocca(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.api.jobs import raccolta_eventi as job

    async def cerca(q: str, *, giorni: int) -> list[Titolo]:
        return []

    async def vietato(*_a: Any) -> list[str]:
        raise AssertionError("non doveva leggere il database")

    monkeypatch.setattr(job, "cerca", cerca)
    monkeypatch.setattr(job.radar_piogge_rare_repo, "comuni_recenti", vietato)
    await job.titoli_per_pericolo(giorni=3, massimi=10)


# ----------------------------------------------------------------- l'estrattore in chat


class _FabbricaVietata:
    provider = "vietata"

    def create(self, agent_role: str) -> Any:
        raise AssertionError("con l'estrattore batch la fabbrica non si tocca")


async def test_con_l_estrattore_batch_la_fabbrica_non_si_usa() -> None:
    impostazioni = cast(Any, Settings)(_env_file=None, llm=LLMSettings())
    assert impostazioni.llm.events_extractor == "batch"
    out = await raccogli(impostazioni, cast(Any, _FabbricaVietata()))
    assert out == {"status": "skipped", "reason": "LLM__MODELS__EVENTI non dichiarato"}


@respx.mock
async def test_l_estrattore_chat_passa_dal_ruolo_del_gateway_e_ne_registra_la_spesa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    from decimal import Decimal

    from limen.agents.llm_factory import budget, llamacpp_factory
    from limen.agents.llm_factory.resolver import resolve_llm_factory
    from limen.api.jobs import raccolta_eventi as job
    from limen.data.repos import spesa_llm_repo
    from limen.integrations._http import SharedHttpClient

    gateway = "http://gateway.test:8091"
    # Profilo solo locale e nessuna chiave Claude: la raccolta in chat parte lo stesso.
    impostazioni = cast(Any, Settings)(
        _env_file=None,
        llm=LLMSettings(
            provider="llamacpp",
            local_only=True,
            llamacpp_base_url=gateway,
            events_extractor="chat",
            models={"extractor": "extract"},
        ),
    )
    righe: list[dict[str, Any]] = []

    async def spesa() -> Decimal:
        return Decimal(0)

    async def registra(**kw: Any) -> None:
        righe.append(kw)

    titolo = Titolo(
        "Frana a Lacedonia", "Ottopagine", "https://x/1", datetime.now(UTC) - timedelta(hours=3)
    )

    async def titoli_per_pericolo(**kw: object) -> dict[HazardType, list[Titolo]]:
        return {HazardType.LANDSLIDE: [titolo]}

    async def in_sospeso() -> list[tuple[HazardType, Any]]:
        return []

    monkeypatch.setattr(llamacpp_factory, "get_settings", lambda: impostazioni)
    monkeypatch.setattr(budget, "get_settings", lambda: impostazioni)
    monkeypatch.setattr(budget, "_tetto", budget._nuovo_tetto())
    monkeypatch.setattr(llamacpp_factory, "_pagati_osservati", set())
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese", spesa)
    monkeypatch.setattr(spesa_llm_repo, "spesa_del_mese_dei_modelli", _nessuna_spesa_openai)
    monkeypatch.setattr(spesa_llm_repo, "registra", registra)
    monkeypatch.setattr(job, "connessione_dedicata", _lock(True))
    monkeypatch.setattr(job.candidati_eventi_repo, "in_sospeso", in_sospeso)
    monkeypatch.setattr(job, "titoli_per_pericolo", titoli_per_pericolo)
    route = respx.post(f"{gateway}/v1/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "extract",
                "choices": [{"message": {"content": '{"events": []}'}}],
                "usage": {"prompt_tokens": 800, "completion_tokens": 20},
            },
            headers={"x-litellm-model-name": "openai/extract-8b"},
        )
    )
    await SharedHttpClient.aclose()
    try:
        out = await raccogli(impostazioni, resolve_llm_factory(impostazioni))
    finally:
        await SharedHttpClient.aclose()

    assert route.called
    assert {json.loads(c.request.content)["model"] for c in route.calls} == {"extract"}
    # Una riga per chiamata, scritta dal client del gateway con il suo ruolo:
    # nessun batch, nessun consumo registrato dal job.
    assert len(righe) == route.call_count
    assert {r["origine"] for r in righe} == {job.RUOLO_CHAT}
    assert out["estrattore"] == "chat"
    assert out["titoli"] == {"landslide": 1}
