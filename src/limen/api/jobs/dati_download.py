"""I download dei dati statici, eseguiti dal worker (#402, epic #409).

Non è una cadenza: un download parte quando qualcuno lo chiede (oggi
``limen data download``, domani la pagina di installazione), quindi il worker
non lo schedula ma lo **ascolta** — ``LISTEN dati_download`` — e all'avvio
riprende quello che un riavvio aveva interrotto. Uno alla volta: le sorgenti
sono servizi pubblici, e due download da 20 GB in parallelo non finirebbero
prima.

L'avanzamento non chiede niente ai downloader, che sono di tre moduli e di un
pacchetto esterno (``ispra-idrogeo``): un osservatore misura ogni pochi
secondi i file che la voce sta scrivendo (``.part`` compresi) e lo salva.
Il totale è il ``peso_gb`` del catalogo, una stima dichiarata come tale.

Un file scaricato non è ancora un dato: finita la coda, se qualcosa è arrivato,
il consumatore accoda l'**elaborazione** (#405), che porta i file nelle celle.
Gira in un processo a parte: per tutta Italia sono ore di raster, e nel processo
del worker terrebbero fermo lo sweep orario. I fattori per cella sono idempotenti
sul costo, quindi rifarla dopo un download piccolo non ricalcola i raster.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import shutil
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import httpx
from ispra_idrogeo import Dataset, Mosaic

from limen.config.catalogo_dati import CatalogoDati, carica_catalogo
from limen.config.percorsi import cartella_geoserver, radice_dati
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.data.repos import cell_static_factors_repo
from limen.data.repos import dati_download_repo as repo
from limen.integrations.openmeteo.profile import on_instance

log = get_logger(__name__)

#: Ogni quanto l'osservatore scrive i byte scaricati.
INTERVALLO_AVANZAMENTO_S = 5.0
#: Se un NOTIFY si perde, la coda si rilegge comunque entro questo tempo.
ATTESA_MASSIMA_S = 300.0
#: Dopo un errore del database il consumatore riprova, non muore.
PAUSA_DOPO_ERRORE_S = 30.0
#: Lo script dei dati statici, dove lo mette l'immagine.
_SCRIPT_STATICI = "/app/scripts/load_static_data.sh"
#: Dopo i fattori per cella: quello che lo script lascia a `nuovo_host.sh`.
_PASSI_FINALI = (
    "seed-municipalities",
    "ingest-events",
    "calibrate",
    "rain-gauges-sync",
    # La copertura del suolo per firms_client.trust (#714): lo script statico qui
    # gira senza download (LIMEN_STATICI_SCARICA=0), il comando scarica da solo.
    "worldcover-sync",
)


class DownloadFallitoError(RuntimeError):
    """Un errore già scritto per chi installa."""


@dataclass(frozen=True, slots=True)
class Procuratore:
    scarica: Callable[[], Awaitable[None]]
    #: I file e le cartelle che il download scrive, per misurarne l'avanzamento.
    file: Callable[[], Iterable[Path]]


def _idrogeo(
    scelti: Callable[[], Awaitable[list[Dataset]]],
) -> Callable[[], Awaitable[None]]:
    async def scarica() -> None:
        from limen.integrations.idrogeo.geodati import scarica_idrogeo

        dove = cartella_geoserver()
        dove.mkdir(parents=True, exist_ok=True)
        file = await scelti()
        esito = await scarica_idrogeo(file, get_settings().geodati, dove)
        if esito.falliti:
            primo = next(iter(esito.falliti.values()))
            raise DownloadFallitoError(
                f"{len(esito.falliti)} file su {len(file)} non sono arrivati da IdroGEO "
                f"(il primo: {primo[:150]}). Riprova: quelli già scaricati non si riscaricano."
            )

    return scarica


def _mosaico(nome: Mosaic) -> Callable[[], Awaitable[list[Dataset]]]:
    async def scelti() -> list[Dataset]:
        from ispra_idrogeo import mosaic

        return [mosaic(nome)]

    return scelti


async def _iffi() -> list[Dataset]:
    """I file IFFI delle sole regioni seminate (#407): sono per regione."""
    from limen.data.repos.aoi_repo import list_aoi_ids
    from limen.data.seed.loader import load_regions
    from limen.integrations.idrogeo.geodati import aree_iffi, iffi

    seminate = set(await list_aoi_ids())
    if not seminate:
        raise DownloadFallitoError(
            "Nessuna regione seminata: l'inventario frane si scarica regione per regione. "
            "Esegui prima `limen seed`."
        )
    codici = [int(a.metadata["cod_reg"]) for a in load_regions() if a.id in seminate]
    return iffi(aree_iffi(codici))


async def _dtm() -> None:
    from limen.integrations.geoserver_source.dati_base import dtm

    dove = cartella_geoserver()
    # Il mosaico rielaborato (`gdalbuildvrt` sulle tessere) vale quanto il file di Zenodo:
    # `load_static_data.sh` lo preferisce, e `dtm()` da solo non lo vede —
    # 22 GB riscaricati per niente.
    if (dove / "dtm" / "dtm5m.vrt").exists():
        return
    await dtm(dove)


async def _corine() -> None:
    from ispra_idrogeo import IdroGEO

    from limen.integrations._http import SharedHttpClient
    from limen.integrations.geoserver_source.dati_base import corine, corine_raster

    dove = cartella_geoserver()
    await corine(IdroGEO(await SharedHttpClient.get(), retries=0), dove)
    await corine_raster(dove)


async def _confini_comuni() -> None:
    from ispra_idrogeo import IdroGEO

    from limen.integrations._http import SharedHttpClient
    from limen.integrations.geoserver_source.dati_base import istat

    dove = cartella_geoserver()
    dove.mkdir(parents=True, exist_ok=True)
    await istat(IdroGEO(await SharedHttpClient.get(), retries=0), dove)


async def _litologia() -> None:
    from limen.integrations.geoserver_source.dati_base import geolitologia

    await geolitologia(cartella_geoserver())


async def _impermeabilizzazione() -> None:
    from limen.integrations.imperviousness.fetch import _resolve_dest, fetch_imperviousness
    from limen.integrations.wekeo import WekeoError

    if _resolve_dest(None).exists():
        return
    try:
        path = await fetch_imperviousness()
    except WekeoError as exc:
        raise DownloadFallitoError(str(exc)) from exc
    if path is None:
        raise DownloadFallitoError(
            "Nessuna regione seminata: il riquadro da scaricare viene dalle regioni. "
            "Esegui prima `limen seed`."
        )


def _cartella_impermeabilizzazione() -> list[Path]:
    from limen.integrations.imperviousness.fetch import _resolve_dest

    return [_resolve_dest(None).parent]


async def _acqua_temporanea() -> None:
    from limen.integrations.water_wetness.fetch import _resolve_dest, fetch_water_wetness

    if _resolve_dest(None).exists():
        return
    if await fetch_water_wetness() is None:
        raise DownloadFallitoError(
            "Nessuna regione seminata: il riquadro da scaricare viene dalle regioni. "
            "Esegui prima `limen seed`."
        )


def _cartella_acqua_temporanea() -> list[Path]:
    from limen.integrations.water_wetness.fetch import _resolve_dest

    return [_resolve_dest(None).parent]


async def _strade() -> None:
    from limen.cli.fetch_static import OSM_PBF_URL, OSM_PBF_URL_ENV, _leggi, _scrivi, osm

    radice = radice_dati()
    radice.mkdir(parents=True, exist_ok=True)
    manifest = _leggi(radice)
    await osm(radice, manifest, os.environ.get(OSM_PBF_URL_ENV) or OSM_PBF_URL)
    _scrivi(radice, manifest)


async def _perimetri_effis() -> None:
    from limen.cli.effis_sync import sincronizza
    from limen.data.repos.aoi_repo import list_aoi_ids

    regioni = len(await list_aoi_ids())
    if not regioni:
        raise DownloadFallitoError(
            "Nessuna regione seminata: i perimetri si cercano regione per regione. "
            "Esegui prima `limen seed`."
        )
    conti = await sincronizza(forzato=False)
    if conti["falliti"]:
        raise DownloadFallitoError(
            f"EFFIS non ha risposto per {conti['falliti']} regioni su {regioni}: riprova."
        )


async def _catasti_incendi() -> None:
    from limen.cli.catasti_incendi import sincronizza

    conti = await sincronizza(forzato=False)
    if conti["falliti"]:
        raise DownloadFallitoError(
            f"{conti['falliti']} catasti regionali su {conti['enti']} non hanno risposto: riprova."
        )


async def _storico_firms() -> None:
    from limen.cli.ingest_fire_history import scarica_e_ingerisci

    if await scarica_e_ingerisci() != 0:
        raise DownloadFallitoError("L'archivio FIRMS non ha restituito rilevazioni: riprova.")


def _cartella_firms() -> list[Path]:
    from limen.integrations.firms.archive import cartella_cache

    return [cartella_cache()]


async def _esposizione() -> None:
    from limen.integrations.idrogeo.esposizione import sync_esposizione

    await sync_esposizione()


def _cartella_esposizione() -> list[Path]:
    from limen.integrations.idrogeo.esposizione import cartella

    return [cartella()]


def _cartella_catasti() -> list[Path]:
    from limen.cli.catasti_incendi import cartella

    return [cartella()]


def procuratori() -> dict[str, Procuratore]:
    """Come si procura ogni voce del catalogo che si scarica.

    Le voci derivate (``deriva_da``) non sono qui: si calcolano, non si
    scaricano. Un test controlla che ogni altra voce ci sia.
    """
    from ispra_idrogeo import MOSAICS

    pai = get_settings().geodati.mosaico_pai

    def gs(*nomi: str) -> Callable[[], list[Path]]:
        return lambda: [p for nome in nomi for p in cartella_geoserver().glob(nome)]

    return {
        "iffi": Procuratore(_idrogeo(_iffi), gs("*_opendata.zip*")),
        "pai_frana": Procuratore(_idrogeo(_mosaico(pai)), gs(f"{MOSAICS[pai]}.zip*")),
        "idraulica": Procuratore(
            _idrogeo(_mosaico("idraulica")), gs(f"{MOSAICS['idraulica']}.zip*")
        ),
        "dtm": Procuratore(_dtm, gs("dtm/HRDTM5m_v1.3.tif*")),
        "corine": Procuratore(_corine, gs("clc2018_it", "clc2018_it.part")),
        "litologia": Procuratore(_litologia, gs("carta_geolitologica*")),
        "comuni": Procuratore(_confini_comuni, gs("Limiti01012023_g*")),
        "pir_comuni": Procuratore(_esposizione, _cartella_esposizione),
        "impermeabilizzazione": Procuratore(_impermeabilizzazione, _cartella_impermeabilizzazione),
        "acqua_temporanea": Procuratore(_acqua_temporanea, _cartella_acqua_temporanea),
        "strade": Procuratore(_strade, lambda: [radice_dati() / "osm"]),
        # Lo stesso estratto: `osm` ricava tutti i file che mancano.
        "edifici_sensibili": Procuratore(_strade, lambda: [radice_dati() / "osm"]),
        "perimetri_effis": Procuratore(_perimetri_effis, list),
        "catasti_incendi": Procuratore(_catasti_incendi, _cartella_catasti),
        "firms_storico": Procuratore(_storico_firms, _cartella_firms),
    }


def misura_byte(percorsi: Iterable[Path]) -> int:
    """I byte su disco sotto ``percorsi``: file, o tutto il contenuto delle cartelle."""
    totale = 0
    for p in percorsi:
        try:
            if p.is_dir():
                totale += sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            elif p.is_file():
                totale += p.stat().st_size
        except OSError:  # un .part rinominato mentre lo si misura
            continue
    return totale


def messaggio(exc: BaseException, fonte: str) -> str:
    """L'errore come lo legge chi installa. Il traceback resta nei log."""
    if isinstance(exc, DownloadFallitoError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        codice = exc.response.status_code
        if codice == 404:
            return (
                f"{fonte} non ha più il file all'indirizzo previsto (errore 404): "
                "serve un aggiornamento di Limen."
            )
        if codice in (401, 403):
            return f"{fonte} rifiuta l'accesso (errore {codice}): serve una chiave o un account."
        if codice == 429:
            return f"{fonte} ha ricevuto troppe richieste (errore 429): riprova più tardi."
        return f"Il server di {fonte} ha un problema (errore {codice}): riprova più tardi."
    if isinstance(exc, httpx.TimeoutException):
        return f"Il server di {fonte} non ha risposto in tempo: riprova più tardi."
    if isinstance(exc, httpx.TransportError):
        return f"Impossibile raggiungere {fonte}: controlla che il server abbia accesso a Internet."
    if isinstance(exc, PermissionError):
        return (
            f"Limen non può scrivere in {exc.filename}: la cartella deve essere scrivibile "
            "dall'utente del worker."
        )
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "Spazio su disco esaurito: libera spazio sotto DATA_ROOT e riprova."
    if isinstance(exc, RuntimeError):
        # I downloader di Limen scrivono già i loro errori in italiano.
        return str(exc)[:300]
    return (
        f"Errore imprevisto ({type(exc).__name__}) scaricando da {fonte}: "
        "il dettaglio è nei log del worker."
    )


async def _esegui_passo(nome: str, *comando: str, ambiente: dict[str, str]) -> str | None:
    """Il nome del passo se è fallito. L'output va nei log del worker."""
    log.info("dati_elaborazione.passo", passo=nome)
    processo = await asyncio.create_subprocess_exec(*comando, env=ambiente)
    try:
        codice = await processo.wait()
    except asyncio.CancelledError:
        # Il worker si sta fermando: l'elaborazione riparte al prossimo avvio,
        # e due giri insieme scriverebbero sulle stesse tabelle.
        with contextlib.suppress(ProcessLookupError):
            processo.terminate()
        raise
    if codice != 0:
        log.warning("dati_elaborazione.passo_fallito", passo=nome, codice=codice)
        return nome
    return None


async def elabora_dati() -> None:
    """Porta nelle celle i file scaricati, con lo script di sempre.

    Un passo fallito non ferma gli altri: la calibrazione sui fattori che ci
    sono vale più di una pagina ferma, e ogni passo si può rifare.
    """
    bash = shutil.which("bash") or "bash"
    limen = shutil.which("limen") or "limen"
    ambiente = os.environ | {"LIMEN_STATICI": "qui", "LIMEN_STATICI_SCARICA": "0"}
    passi = list(_PASSI_FINALI)
    # Dall'archivio ERA5, che sull'API pubblica consumerebbe il tetto giornaliero
    # dello sweep: il riferimento della pioggia (senza, le frane restano su Caine
    # e segnalano anche a cielo sereno) e la catena FWI.
    if on_instance("archive"):
        passi += ["fwi-backfill", "rain-accumulation-climatology"]
        if radice := os.getenv("DATA_ROOT"):
            ambiente.setdefault("LIMEN_RAIN_ACC_FILE", f"{radice}/clima/clima_pioggia.json")
    else:
        log.info("dati_elaborazione.archivio_saltato", motivo="nessuna istanza Open-Meteo propria")
    falliti = [
        await _esegui_passo("fattori per cella", bash, _SCRIPT_STATICI, ambiente=ambiente),
        *[await _esegui_passo(p, limen, p, ambiente=ambiente) for p in passi],
    ]
    if nomi := [f for f in falliti if f is not None]:
        raise DownloadFallitoError(
            f"Non è riuscito: {', '.join(nomi)}. Il dettaglio è nei log del worker; "
            "si può riprovare, i fattori già calcolati non si ricalcolano."
        )


async def statici_all_avvio() -> None:
    """I fattori per cella all'avvio del worker, al posto di `make up` sull'host,
    **solo se mancano** (un'installazione nuova).

    Lo stesso script, senza rete (i download restano a `scripts/init_data.sh`,
    `scripts/load_static_data.sh` e alla pagina di installazione). Gira nel container del
    worker e ne divide la memoria: il 9/12/2026, su una VM di 8 GB con i
    fattori già caricati, la geoserver-sync lì dentro è finita OOMKilled, e il
    kernel poteva scegliere il worker. Con i fattori già presenti quindi non
    parte: un layer nuovo resta a `scripts/load_static_data.sh`. Fuori dall'immagine lo
    script non c'è, e non si fa niente.
    """
    if not Path(_SCRIPT_STATICI).is_file():
        log.info("dati_statici.avvio_saltato", motivo="script assente")
        return
    if await cell_static_factors_repo.any_factors():
        log.info("dati_statici.avvio_saltato", motivo="fattori già caricati")
        return
    bash = shutil.which("bash") or "bash"
    ambiente = os.environ | {"LIMEN_STATICI": "qui", "LIMEN_STATICI_SCARICA": "0"}
    fallito = await _esegui_passo("fattori per cella", bash, _SCRIPT_STATICI, ambiente=ambiente)
    log.info("dati_statici.avvio_finito", riuscito=fallito is None)


class ConsumatoreDownload:
    """Il task del worker che esegue la coda dei download."""

    def __init__(
        self,
        *,
        catalogo: CatalogoDati | None = None,
        da_procurare: dict[str, Procuratore] | None = None,
        intervallo_s: float = INTERVALLO_AVANZAMENTO_S,
        elabora: Callable[[], Awaitable[None]] = elabora_dati,
        all_avvio: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        # Caricati al primo uso, dentro il ciclo protetto: un `dati.yaml`
        # malformato deve spegnere i download, non il worker e lo sweep orario.
        self._catalogo = catalogo
        self._procuratori = da_procurare
        self._intervallo_s = intervallo_s
        self._elabora = elabora
        self._all_avvio = all_avvio
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._ciclo())

    async def _avvio(self) -> None:
        # Nello stesso task della coda e prima di lei: un'elaborazione chiesta
        # dalla pagina di installazione non gira mai insieme a questa.
        if self._all_avvio is None:
            return
        try:
            await self._all_avvio()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning(
                "dati_statici.avvio_fallito", error=str(exc)[:300], error_type=type(exc).__name__
            )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(BaseException):
                await self._task

    async def _ciclo(self) -> None:
        await self._avvio()
        while True:
            try:
                if self._catalogo is None:
                    self._catalogo = carica_catalogo()
                if self._procuratori is None:
                    self._procuratori = procuratori()
                riprese = await repo.riaccoda_interrotte()
                if riprese:
                    log.info("dati_download.riprese", voci=riprese)
                await self._ascolta()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning(
                    "dati_download.consumatore_fermo",
                    error=str(exc)[:300],
                    error_type=type(exc).__name__,
                )
                await asyncio.sleep(PAUSA_DOPO_ERRORE_S)

    async def _ascolta(self) -> None:
        sveglia = asyncio.Event()

        def _notifica(*_: object) -> None:
            sveglia.set()

        async with acquire() as conn:
            await conn.add_listener(repo.CANALE, _notifica)
            try:
                while True:
                    # Prima di svuotare la coda, non dopo: un NOTIFY che arriva
                    # mentre si scarica fa ripassare subito, invece di perdersi.
                    sveglia.clear()
                    await self.svuota_coda()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(sveglia.wait(), timeout=ATTESA_MASSIMA_S)
            finally:
                await conn.remove_listener(repo.CANALE, _notifica)

    async def svuota_coda(self) -> None:
        arrivato = False
        while True:
            voce = await repo.prendi_prossima()
            if voce is None:
                if not arrivato:
                    return
                # In coda e non chiamata qui: un riavvio la riprende come ogni voce.
                arrivato = False
                await repo.accoda([repo.ELABORAZIONE], byte_totali={})
            elif voce == repo.ELABORAZIONE:
                # Chiesta a mano durante un download: copre anche quel download.
                arrivato = False
                await self.elabora()
            elif voce.startswith(repo.PREFISSO_REGIONE):
                # Una regione nuova va portata nelle celle anche senza download.
                arrivato = await self.semina(voce) or arrivato
            elif await self.esegui(voce):
                arrivato = True

    async def elabora(self) -> None:
        async with repo.blocco_download() as libero:
            if not libero:
                await repo.chiudi(
                    repo.ELABORAZIONE,
                    errore=(
                        "Un download (`scripts/load_static_data.sh` o `limen geodata-sync`) "
                        "sta scrivendo i file da caricare: riprova quando ha finito."
                    ),
                )
                return
            errore: str | None = None
            try:
                await self._elabora()
            except Exception as exc:
                errore = (
                    str(exc)
                    if isinstance(exc, DownloadFallitoError)
                    else f"Errore imprevisto ({type(exc).__name__}): il dettaglio è nei log "
                    "del worker."
                )
                log.warning(
                    "dati_elaborazione.errore",
                    error=str(exc)[:300],
                    error_type=type(exc).__name__,
                    exc_info=True,
                )
            await repo.chiudi(repo.ELABORAZIONE, errore=errore)
            log.info("dati_elaborazione.fine", ok=errore is None)

    async def semina(self, voce: str) -> bool:
        """Semina la regione della voce (#407); ``True`` se ora ha celle da riempire.

        I fattori per cella hanno l'impronta per ``(aoi_id, passo)`` (#101),
        quindi l'elaborazione che segue calcola la regione nuova e salta le
        altre. Se l'inventario frane era già scaricato, si scaricano anche i
        file della regione nuova: sono per regione, e gli altri restano.
        """
        from limen.cli.seed import scegli
        from limen.cli.seed import semina as semina_aoi

        aoi_id = voce.removeprefix(repo.PREFISSO_REGIONE)
        errore: str | None = None
        try:
            await semina_aoi(scegli([aoi_id]))
        except KeyError:
            errore = f"La regione {aoi_id} non è nel seme di Limen."
        except Exception as exc:
            errore = f"Errore imprevisto ({type(exc).__name__}): il dettaglio è nei log del worker."
            log.warning(
                "dati_regione.errore",
                aoi_id=aoi_id,
                error=str(exc)[:300],
                error_type=type(exc).__name__,
                exc_info=True,
            )
        await repo.chiudi(voce, errore=errore)
        log.info("dati_regione.fine", aoi_id=aoi_id, ok=errore is None)
        if errore is not None:
            return False
        iffi = next((r for r in await repo.elenco() if r.voce == "iffi"), None)
        if iffi is not None and iffi.stato == "fatto":
            from limen.core.installazione import byte_stimati

            await repo.accoda(
                ["iffi"], byte_totali=byte_stimati(self._catalogo or carica_catalogo())
            )
        return True

    async def esegui(self, voce: str) -> bool:
        """Scarica la voce; ``True`` se ora c'è qualcosa da portare nelle celle."""
        catalogo = self._catalogo or carica_catalogo()
        procuratori_ = self._procuratori if self._procuratori is not None else procuratori()
        procuratore = procuratori_.get(voce)
        if procuratore is None:
            await repo.chiudi(
                voce, errore="Questo dato non si scarica: Limen lo calcola da un altro."
            )
            return False
        async with repo.blocco_download() as libero:
            if not libero:
                await repo.chiudi(
                    voce,
                    errore=(
                        "Un altro download (`scripts/load_static_data.sh` o `limen geodata-sync`) "
                        "sta scrivendo negli stessi file: riprova quando ha finito."
                    ),
                )
                return False
            return await self._scarica(voce, procuratore, catalogo.voce(voce).fonte)

    async def _scarica(self, voce: str, procuratore: Procuratore, fonte: str) -> bool:
        log.info("dati_download.inizio", voce=voce)
        osservatore = asyncio.create_task(self._osserva(voce, procuratore))
        errore: str | None = None
        try:
            await procuratore.scarica()
        except Exception as exc:
            errore = messaggio(exc, fonte)
            log.warning(
                "dati_download.errore",
                voce=voce,
                error=str(exc)[:300],
                error_type=type(exc).__name__,
                exc_info=True,
            )
        finally:
            osservatore.cancel()
            with contextlib.suppress(BaseException):
                await osservatore
        fatti = await asyncio.to_thread(misura_byte, list(procuratore.file()))
        await repo.chiudi(voce, errore=errore, byte_fatti=fatti)
        log.info("dati_download.fine", voce=voce, ok=errore is None, byte=fatti)
        return errore is None

    async def _osserva(self, voce: str, procuratore: Procuratore) -> None:
        while True:
            fatti = await asyncio.to_thread(misura_byte, list(procuratore.file()))
            await repo.avanza(voce, fatti)
            await asyncio.sleep(self._intervallo_s)


__all__ = [
    "ConsumatoreDownload",
    "DownloadFallitoError",
    "Procuratore",
    "elabora_dati",
    "messaggio",
    "misura_byte",
    "procuratori",
    "statici_all_avvio",
]
