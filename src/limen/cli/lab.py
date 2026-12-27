"""``limen lab`` — il laboratorio degli esperimenti (#834).

    limen lab add "C9 Liguria +24 h" --aoi it-liguria \\
        -p LIMEN_BACKTEST_START=2024-02-03T00:00Z -p LIMEN_BACKTEST_END=2024-12-31T23:00Z \\
        -p LIMEN_BACKTEST_PIOGGIA=emessa -p LIMEN_BACKTEST_ANTICIPO=24
    limen lab list
    limen lab cancel 12
    limen lab decide 12 NO-GO --note "carico 31 %, sopra il 10 %"
    limen lab run          # il container limen-lab: la coda, una corsa alla volta
    limen lab agents          # il container limen-lab-agents: i job con un modello

    limen lab program       # mette in coda le corse nuove del programma
    limen lab propose-from-failures [--enqueue]  # dagli errori di failure-report (#875)
    limen lab history 871      # corse, metriche e decisioni di un'issue o di un'impronta (JSON)
    limen lab review 12       # la revisione scientifica di una misura finita (#877)
    limen lab book           # il registro della ricerca nel libro (docs/book/registro, #881)

Ogni esperimento è un comando di misura di ``limen`` (``backtest``,
``backtest-flood``, ``backtest-wildfire``, ``verifications-report``, …: l'elenco
e le sue regole sono in ``limen.core.lab``) in un processo figlio, con le sue
variabili ``LIMEN_*`` e una cartella propria per report, metriche e log. Il
figlio scrive i log in JSON; il runner ne legge le righe di avanzamento e le
porta nel database, dove la pagina ``#/laboratorio`` le mostra mentre la corsa
avanza. All'avvio il container mette in coda le corse nuove del programma
(``config/lab_programma.yaml``), una per issue di misura.

Il laboratorio misura e basta. ``LIMEN_BACKTEST_CHALLENGER`` non è ammesso,
perché quel backtest scrive il tag ``promoted`` di MLflow, e la promozione è
una decisione umana. Anche ``decidi`` è un comando, e nessuna metrica la scrive
da sola.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import socket
import sys
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from limen.cli import lab_fingerprint
from limen.config.settings import LabSettings, get_settings
from limen.core import lab_control, lab_scheduler
from limen.core.lab import (
    COMANDI,
    PREFISSI_DI_MISURA,
    ParametriNonValidiError,
    command_hazard,
    credenziale_esclusa,
    due_now,
    exposure_window,
    next_not_before,
    periodic_name,
    prerequisite_inputs,
    programma,
    series_missing,
    valida,
)
from limen.core.lab_control import Esito
from limen.core.lab_fingerprint import duplicate_warning
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import forecast_checks_repo
from limen.data.repos import lab_holdout_repo as holdout_repo

log = get_logger(__name__)

#: Quante righe finali dell'output finiscono nell'errore di una corsa fallita.
RIGHE_ERRORE = 30


def leggi_parametri(coppie: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for coppia in coppie:
        chiave, uguale, valore = coppia.partition("=")
        if not uguale or not chiave:
            raise ParametriNonValidiError(f"parametro senza '=': {coppia}")
        out[chiave.strip()] = valore.strip()
    return out


def avanzamento_da_riga(riga: str) -> dict[str, Any] | None:
    """Pure: dalla riga JSON di un log del backtest, l'avanzamento, se ne porta.

    ``backtest.avanzamento`` dà le ore rigiocate; ogni altro evento dice solo
    la fase (caricamento della regione, scaricamento della pioggia, …).
    """
    try:
        evento = json.loads(riga)
    except ValueError:
        return None
    if not isinstance(evento, dict) or not isinstance(evento.get("event"), str):
        return None
    nome: str = evento["event"]
    if nome == "backtest.avanzamento":
        return {
            "fase": "replay",
            "aoi": evento.get("aoi_id"),
            "ore_fatte": evento.get("ore_fatte"),
            "ore_totali": evento.get("ore_totali"),
        }
    if nome.startswith(
        ("backtest", "openmeteo.snapshot", "misura", "verifiche", "shadow", "failure_report")
    ):
        return {"fase": nome}
    return None


def uscita(codice: int | None) -> str:
    """Il codice d'uscita del figlio in parole: -9 è quasi sempre il limite di
    memoria del container (``LIMEN_LAB_MEMORY``), che uccide senza log."""
    if codice == -9:
        return "uscito con -9: ucciso, di solito per la memoria del container (LIMEN_LAB_MEMORY)"
    return f"uscito con {codice}"


def risultato(
    cartella: Path,
) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
    """Metriche, report e provenienza della corsa, dalla sua cartella.

    I backtest di frane, alluvioni e incendi (e le ricerche) scrivono le
    metriche accanto al report; gli altri comandi solo il report, e allora le
    metriche sono ``None``. Più report
    (una misura per regione) diventano un testo solo. Solleva
    ``FileNotFoundError`` se il comando è uscito senza report: una corsa senza
    numeri non è finita.
    """
    metriche = sorted(cartella.glob("*.metriche.json"))
    if len(metriche) > 1:
        raise FileNotFoundError(f"attese le metriche di un report, trovate {len(metriche)}")
    if metriche:
        base = metriche[0].name.removesuffix(".metriche.json")
        reports = [cartella / f"{base}.md"]
    else:
        reports = sorted(cartella.glob("*.md"))
        if not reports:
            raise FileNotFoundError("il comando non ha scritto nessun report")
    gemello = reports[0].with_name(reports[0].name.removesuffix(".md") + ".provenienza.json")
    prov = json.loads(gemello.read_text(encoding="utf-8")) if gemello.exists() else None
    testo = "\n\n---\n\n".join(r.read_text(encoding="utf-8") for r in reports)
    return (
        json.loads(metriche[0].read_text(encoding="utf-8")) if metriche else None,
        testo,
        prov,
    )


def risorse_da_proc(status: str, stat: str, tick: int) -> dict[str, float]:
    """Pure: picco di memoria (GB) e CPU (s) da ``/proc/<pid>/status`` e ``stat``.

    ``VmHWM`` è il picco del processo, non l'uso del momento: il valore che
    dice se una corsa sta in ``LIMEN_LAB_MEMORY`` (#871). Un campo che manca
    resta fuori, non vale zero.
    """
    out: dict[str, float] = {}
    for riga in status.splitlines():
        if riga.startswith("VmHWM:"):
            out["picco_gb"] = round(int(riga.split()[1]) / 1024 / 1024, 3)
    # Il nome del comando (campo 2) può contenere spazi: si conta dopo la ')'.
    campi = stat.rpartition(")")[2].split()
    if len(campi) > 12 and tick > 0:
        out["cpu_s"] = round((int(campi[11]) + int(campi[12])) / tick, 1)
    return out


def _campiona(pid: int) -> dict[str, float]:
    """Le risorse del figlio dove c'è ``/proc`` (il container); altrove nessuna."""
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return {}
    return risorse_da_proc(status, stat, os.sysconf("SC_CLK_TCK"))


def identificativo_runner() -> str:
    """Chi corre: host, processo e un nonce, perché un riavvio è un runner nuovo."""
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


def ambiente(
    base: Mapping[str, str], parametri: Mapping[str, str], cartella: Path
) -> dict[str, str]:
    """Pure: l'ambiente del figlio. I log in JSON, perché il runner li legge.

    Le variabili di misura del processo (``PREFISSI_DI_MISURA``) non passano:
    le sole sono quelle della riga. Una ``LIMEN_BACKTEST_CHALLENGER`` rimasta
    nella shell trasformerebbe ogni corsa in un backtest che promuove, e una ``_START`` ereditata
    cambierebbe la misura senza comparire fra i parametri mostrati.

    Nemmeno le credenziali che una misura non usa (``credenziale_esclusa``,
    #873): chiavi dei modelli, token, password di posta e dei sensori.
    """
    return {
        **{
            k: v
            for k, v in base.items()
            if not k.startswith(PREFISSI_DI_MISURA) and not credenziale_esclusa(k)
        },
        **parametri,
        "LOG_JSON": "true",
        "LIMEN_REPORTS_DIR": str(cartella),
        "LIMEN_SENZA_DOTENV": "1",
        "LIMEN_SENZA_MIGRAZIONI": "1",
    }


class IngressiMancantiError(RuntimeError):
    """Un prerequisito finito non ha i file che la corsa legge."""


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for blocco in iter(lambda: f.read(1 << 20), b""):
            h.update(blocco)
    return h.hexdigest()


async def risolvi_ingressi(
    parametri: Mapping[str, str], dopo: Sequence[str], cartella_lab: Path
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """``dopo:<glob>`` diventa l'elenco esplicito dei file dei prerequisiti (#871).

    Per ogni prerequisito si guarda solo l'ultimo tentativo riuscito della
    sua corsa finita più recente: mai un tentativo fallito, mai la cartella
    di un'altra corsa. Ritorna i parametri risolti e il manifest (file,
    corsa, tentativo, sha256). Un prerequisito senza file solleva: una misura
    con un ingresso mancante sarebbe parziale.
    """
    globs = prerequisite_inputs(parametri)
    if not globs:
        return dict(parametri), []
    trovati = await repo.risultati_finiti(list(dopo))
    risolti = dict(parametri)
    manifest: list[dict[str, Any]] = []
    for variabile, glob in sorted(globs.items()):
        percorsi: list[str] = []
        for nome in dopo:
            r = trovati.get(nome)
            if r is None:
                raise IngressiMancantiError(f"«{nome}» non è finito")
            base = Path(r.cartella) if r.cartella else cartella_lab / str(r.esperimento_id)
            files = sorted(base.glob(glob))
            if not files:
                raise IngressiMancantiError(f"«{nome}» non ha file {glob} in {base}")
            for f in files:
                percorsi.append(str(f))
                manifest.append(
                    {
                        "variable": variabile,
                        "experiment_id": r.esperimento_id,
                        "attempt": r.tentativo,
                        "prerequisite": nome,
                        "file": str(f),
                        "bytes": f.stat().st_size,
                        "sha256": _sha256(f),
                    }
                )
        risolti[variabile] = ",".join(percorsi)
    return risolti, manifest


async def _registra_impronta(
    esperimento: repo.Esperimento, ingressi: Sequence[Mapping[str, Any]]
) -> None:
    """L'impronta del tentativo, sul codice e sui dati con cui parte davvero (#871).

    Sui parametri della riga (``dopo:<glob>``, non i percorsi risolti, che
    contengono la cartella del tentativo) più lo sha256 di ogni ingresso. Un
    errore qui non ferma una misura: il tentativo resta senza impronta."""
    try:
        impronta, documento = await lab_fingerprint.current(
            esperimento.comando,
            esperimento.hazard_type,
            esperimento.parametri,
            esperimento.argomenti,
            inputs=[str(i["sha256"]) for i in ingressi],
        )
        await repo.set_attempt_fingerprint(
            esperimento.id, esperimento.tentativo, impronta, documento
        )
    except Exception:
        log.exception("lab.fingerprint.fallita", esperimento=esperimento.id)


async def esegui_uno(esperimento: repo.Esperimento, cfg: LabSettings, *, runner: str) -> str:
    """Una corsa: il figlio, l'avanzamento nel database, l'esito. Ritorna lo stato.

    Ogni tentativo ha la sua cartella, ``<id>/<tentativo>``: i file di una corsa
    precedente non si cancellano (#871).
    """
    commit = os.environ.get("LIMEN_COMMIT") or None
    try:
        parametri = valida(esperimento.comando, esperimento.parametri, esperimento.argomenti)
    except ParametriNonValidiError as exc:
        await repo.chiudi(esperimento.id, stato="fallito", errore=str(exc), commit_sha=commit)
        return "fallito"
    if (mancante := series_missing(esperimento.comando, parametri)) is not None:
        await repo.chiudi(
            esperimento.id,
            stato="annullato",
            errore=f"nessuna serie trovata per {mancante}",
            commit_sha=commit,
        )
        return "annullato"
    try:
        parametri, ingressi = await risolvi_ingressi(
            parametri, esperimento.dipende_da, cfg.cartella
        )
    except IngressiMancantiError as exc:
        await repo.chiudi(esperimento.id, stato="fallito", errore=str(exc), commit_sha=commit)
        return "fallito"
    await _registra_impronta(esperimento, ingressi)
    rule = COMANDI[esperimento.comando]
    try:
        final = await holdout_repo.register_exposure(
            esperimento.id,
            esperimento.tentativo,
            esperimento.comando,
            command_hazard(esperimento.comando, esperimento.hazard_type, esperimento.argomenti),
            parametri.get(rule.aoi) if rule.aoi else None,
            exposure_window(
                esperimento.comando,
                parametri,
                esperimento.argomenti,
                datetime.now(UTC).date(),
            ),
        )
    except holdout_repo.HoldoutExhaustedError as exc:
        await repo.chiudi(esperimento.id, stato="fallito", errore=str(exc), commit_sha=commit)
        return "fallito"
    if final:
        log.warning("lab.holdout.final_attempt", esperimento=esperimento.id)
    cartella = cfg.cartella / str(esperimento.id) / str(esperimento.tentativo)
    cartella.mkdir(parents=True, exist_ok=True)
    if ingressi:
        (cartella / "inputs.manifest.json").write_text(
            json.dumps(ingressi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        log.info("lab.ingressi", esperimento=esperimento.id, file=len(ingressi))
    inizio = time.monotonic()
    figlio = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "limen.cli.main",
        esperimento.comando,
        *esperimento.argomenti,
        env=ambiente(os.environ, parametri, cartella),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    coda: deque[str] = deque(maxlen=RIGHE_ERRORE)
    ultimo_scritto = 0.0
    stato_corrente: dict[str, Any] = {}
    risorse: dict[str, float] = {}

    def misura() -> None:
        for chiave, valore in _campiona(figlio.pid).items():
            risorse[chiave] = max(valore, risorse.get(chiave, 0.0))

    async def batti() -> None:
        # Il caricamento di una regione grande non scrive righe per minuti:
        # il battito non può dipendere dall'avanzamento.
        while True:
            await asyncio.sleep(cfg.avanzamento_secondi)
            misura()
            # Un errore del database qui non deve far fallire una misura di
            # ore già fatta: il battito riprova al giro dopo.
            try:
                await repo.battito(esperimento.id, runner)
                if "picco_gb" in risorse:
                    await repo.picco_in_corso(
                        esperimento.id, esperimento.tentativo, risorse["picco_gb"]
                    )
                # Una corsa di un runner morto (deploy, riavvio) si vede qui,
                # non alla fine di questa: se no resta «in corso» per ore (#876).
                await _controlla_interrotti(runner, cfg, includi_propri=False)
            except Exception:
                log.exception("lab.battito.fallito", esperimento=esperimento.id)

    def chiusura() -> dict[str, Any]:
        return {
            "codice_uscita": figlio.returncode,
            "risorse": {**risorse, "durata_s": round(time.monotonic() - inizio, 1)},
            "commit_sha": commit,
        }

    async def leggi() -> None:
        nonlocal ultimo_scritto
        assert figlio.stdout is not None
        with (cartella / "corsa.log").open("w", encoding="utf-8") as registro:
            async for grezza in figlio.stdout:
                riga = grezza.decode("utf-8", errors="replace").rstrip("\n")
                registro.write(riga + "\n")
                coda.append(riga)
                nuovo = avanzamento_da_riga(riga)
                if nuovo is None:
                    continue
                stato_corrente.update(nuovo)
                misura()
                adesso = time.monotonic()
                if adesso - ultimo_scritto >= cfg.avanzamento_secondi:
                    ultimo_scritto = adesso
                    stato_corrente["aggiornato"] = datetime.now(UTC).isoformat()
                    await repo.avanza(esperimento.id, stato_corrente)

    battiti = asyncio.create_task(batti())
    try:
        await asyncio.wait_for(
            asyncio.gather(leggi(), figlio.wait()), timeout=cfg.durata_massima_ore * 3600
        )
    except TimeoutError:
        figlio.kill()
        await figlio.wait()
        await repo.chiudi(
            esperimento.id,
            stato="fallito",
            errore=f"oltre {cfg.durata_massima_ore:g} h: fermato\n" + "\n".join(coda),
            **chiusura(),
        )
        return "fallito"
    except asyncio.CancelledError:
        figlio.kill()
        raise
    finally:
        battiti.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await battiti

    if figlio.returncode != 0:
        await repo.chiudi(
            esperimento.id,
            stato="fallito",
            errore=f"{uscita(figlio.returncode)}\n" + "\n".join(coda),
            **chiusura(),
        )
        return "fallito"
    try:
        metriche, report, prov = risultato(cartella)
    except (FileNotFoundError, ValueError) as exc:
        await repo.chiudi(
            esperimento.id, stato="fallito", errore=f"{exc}\n" + "\n".join(coda), **chiusura()
        )
        return "fallito"
    await repo.chiudi(
        esperimento.id,
        stato="finito",
        metriche=metriche,
        report=report,
        provenienza=prov,
        **chiusura(),
    )
    return "finito"


async def accoda_programma(oggi: date | None = None, *, adesso: datetime | None = None) -> int:
    """Le corse del programma che il registro non conosce ancora. Ritorna quante.

    Una corsa con `every` ha il nome del periodo di `oggi` (UTC): una per giorno
    o per settimana, e la dedup per nome del registro la tiene una sola. Una
    corsa con `not_before` nel futuro aspetta (#891).
    """
    adesso = adesso or datetime.now(UTC)
    oggi = oggi or adesso.date()
    # Un controllo illeggibile non ferma il programma: si riprova domani (#1048).
    try:
        controlli = await forecast_checks_repo.due_runs(oggi)
    except Exception as exc:
        log.warning("forecast_checks.degraded", error=str(exc))
        controlli = []
    return await repo.accoda_se_nuove(
        [
            repo.Nuova(
                nome=periodic_name(corsa.nome, corsa.every, oggi) if corsa.every else corsa.nome,
                periodica=corsa.every is not None,
                hazard=corsa.pericolo,
                comando=corsa.comando,
                parametri=corsa.parametri,
                argomenti=corsa.argomenti,
                issue=issue.numero,
                descrizione=corsa.descrizione,
                priorita=corsa.priorita,
                dipende_da=list(corsa.dopo),
            )
            for issue in programma().issue
            for corsa in issue.corse
            if due_now(corsa, adesso)
        ]
        + controlli
    )


async def esegui(cfg: LabSettings) -> int:
    """Il ciclo del container: la coda, una corsa alla volta, finché non lo fermano."""
    from limen.data.db import acquire, close_pool, init_pool
    from limen.data.migrate import wait_for_schema

    settings = get_settings()
    await init_pool(settings.db)
    runner = identificativo_runner()
    try:
        # Il laboratorio segue main da solo: le migrazioni mancanti le aspetta
        # nel ciclo (`_ciclo`), qui basta che lo schema esista.
        if not await wait_for_schema(complete=False):
            log.error("lab.schema.mancante")
            return 1
        # Una corsa pesante alla volta sullo stesso database: un secondo
        # laboratorio aspetta invece di raddoppiare la memoria (il 6/12/2026
        # due misure insieme hanno fatto ripartire la VM Docker). Il lock è
        # della connessione: se il runner muore, cade con lei.
        async with acquire() as guardia:
            while not await guardia.fetchval(
                "SELECT pg_try_advisory_lock(hashtext('limen-lab-runner'))"
            ):
                log.warning("lab.altro_runner_attivo")
                await asyncio.sleep(cfg.intervallo_secondi)
            return await _ciclo(cfg, runner)
    finally:
        await close_pool()


def _oggi_utc() -> date:
    return datetime.now(UTC).date()


def _adesso_utc() -> datetime:
    return datetime.now(UTC)


async def _ciclo(
    cfg: LabSettings,
    runner: str,
    oggi: Callable[[], date] = _oggi_utc,
    adesso: Callable[[], datetime] = _adesso_utc,
) -> int:
    log.info("lab.avviato", cartella=str(cfg.cartella), runner=runner)
    from limen.data.db import acquire
    from limen.data.migrate import migrazioni_mancanti

    # Il giorno UTC in cui il programma è stato messo in coda l'ultima volta:
    # a ogni cambio di giorno si rilegge, per le corse `every`.
    programma_del: date | None = None
    # Il prossimo `not_before` del programma: passato quello si rilegge anche
    # senza cambio di giorno, perché il checkpoint delle 14 UTC non aspetti
    # la mezzanotte (#891).
    rileggi_alle: datetime | None = None
    era_in_pausa = False
    while True:
        # Il laboratorio segue main da solo, l'API no: con una migrazione che
        # l'API non ha ancora applicato non si tocca il registro, nemmeno per
        # il programma (#876).
        async with acquire() as conn:
            mancanti = await migrazioni_mancanti(conn)
        if mancanti:
            log.warning("lab.attende_migrazioni", migrazioni=mancanti)
            await asyncio.sleep(cfg.intervallo_secondi)
            continue
        giorno = oggi()
        ora = adesso()
        if programma_del != giorno or (rileggi_alle is not None and ora >= rileggi_alle):
            # Prima l'identità delle righe di prima della 108: senza, il
            # programma non riconoscerebbe una misura già corsa sotto un altro nome.
            senza = await repo.completa_identita()
            if senza:
                log.info("lab.identita.completate", esperimenti=senza)
            nuove = await accoda_programma(giorno, adesso=ora)
            if nuove:
                log.info("lab.programma.in_coda", corse=nuove)
            programma_del = giorno
            rileggi_alle = next_not_before(programma(), ora)
        await _controlla_interrotti(runner, cfg, includi_propri=True)
        # A ogni giro, anche a coda vuota: una corsa finita, fallita o
        # annullata a mano può chiudere una valutazione di una campagna, e una
        # valutazione fatta solo di corse riusate non mette niente in coda (#876).
        from limen.cli import lab_campaign

        await lab_campaign.advance_all()
        # La pausa è dell'operatore (#884): niente corse nuove, quella in corso
        # è già finita (si esegue qui sopra, una alla volta). La coda si
        # riempie lo stesso: alla ripresa riparte da dove era.
        in_pausa = await lab_control.is_paused()
        if in_pausa != era_in_pausa:
            log.info("lab.in_pausa" if in_pausa else "lab.ripreso")
            era_in_pausa = in_pausa
        if in_pausa:
            await asyncio.sleep(cfg.intervallo_secondi)
            continue
        scelta = await repo.scegli()
        if scelta.chosen is None:
            if scelta.blocked:
                log.info("lab.coda.bloccata", bloccate=dict(scelta.blocked))
            await asyncio.sleep(cfg.intervallo_secondi)
            continue
        # La prima pronta che ci sta in memoria, nell'ordine dello scheduler:
        # una corsa grande non ferma quelle piccole dietro di lei.
        prossima = None
        for candidata in scelta.ranked:
            attesa = await _memoria_insufficiente(await repo.dettaglio(candidata.id))
            if attesa is None:
                prossima = candidata
                break
            log.warning("lab.backpressure", esperimento=candidata.id, motivo=attesa)
        if prossima is None:
            await asyncio.sleep(lab_scheduler.policy().memory.wait_seconds)
            continue
        esperimento = await repo.prendi(prossima.id, runner, str(cfg.cartella))
        if esperimento is None:
            continue
        log.info(
            "lab.esperimento.inizio",
            id=esperimento.id,
            nome=esperimento.nome,
            tentativo=esperimento.tentativo,
        )
        try:
            stato = await esegui_uno(esperimento, cfg, runner=runner)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("lab.esperimento.errore", id=esperimento.id)
            await repo.chiudi(esperimento.id, stato="fallito", errore=repr(exc))
            stato = "fallito"
        log.info("lab.esperimento.fine", id=esperimento.id, stato=stato)
        if stato == "finito":
            from limen.cli import lab_params

            await lab_params.consider_experiment(esperimento.id, apply_switch=cfg.apply)


async def _controlla_interrotti(runner: str, cfg: LabSettings, *, includi_propri: bool) -> None:
    """Le corse perse (deploy, riavvio, sospensione) tornano in coda, al più N volte (#876)."""
    persi, ripresi = await repo.interrotti(
        runner,
        cfg.lease_secondi,
        includi_propri=includi_propri,
        max_ripresi=lab_scheduler.policy().max_interrupted_retries,
    )
    if persi:
        log.warning("lab.interrotti", esperimenti=persi, di_nuovo_in_coda=ripresi)


def _leggi(percorso: str) -> str | None:
    try:
        return Path(percorso).read_text(encoding="utf-8")
    except OSError:
        return None


def memoria_libera() -> tuple[float | None, float | None, float | None]:
    """(GB disponibili nella VM, GB liberi sotto il tetto, tetto del container).

    ``None`` dove non si legge: il controllo allora non blocca."""
    meminfo = _leggi("/proc/meminfo")
    tetto, usata = _leggi("/sys/fs/cgroup/memory.max"), _leggi("/sys/fs/cgroup/memory.current")
    stat = _leggi("/sys/fs/cgroup/memory.stat") or ""
    return (
        None if meminfo is None else lab_scheduler.vm_available_gb(meminfo),
        None
        if tetto is None or usata is None
        else lab_scheduler.container_free_gb(tetto, usata, stat),
        None if tetto is None else lab_scheduler.container_limit_gb(tetto),
    )


async def _memoria_insufficiente(e: repo.Esperimento | None) -> str | None:
    """Il motivo per aspettare, o ``None`` se la corsa può partire (backpressure, #876)."""
    if e is None:
        return None
    p = lab_scheduler.policy()
    vm, libera, tetto = memoria_libera()
    need = lab_scheduler.memory_need_gb(await repo.picchi_gb(e.identita), p, tetto)
    ok, motivo = lab_scheduler.admit(need, vm_available_gb=vm, container_free_gb=libera, p=p)
    return None if ok else motivo


async def _con_pool(azione: Any) -> Any:
    from limen.data.db import close_pool, init_pool

    await init_pool(get_settings().db)
    try:
        return await azione
    finally:
        await close_pool()


def _riga(e: repo.Esperimento) -> str:
    comuni = (e.metriche or {}).get("per_comune") or {}
    misura = ""
    if comuni.get("eventi"):
        colti = comuni["colti_carico"] / comuni["eventi"]
        misura = (
            f"  colti {colti:.0%} di {comuni['eventi']} comuni"
            f" a carico {comuni['carico_effettivo']:.1%}"
        )
    avanz = e.avanzamento or {}
    if e.stato == "in_corso" and avanz.get("ore_totali"):
        misura = f"  {avanz['ore_fatte'] / avanz['ore_totali']:.0%}"
    decisione = f"  [{e.decisione}]" if e.decisione else ""
    tentativo = f"  (tentativo {e.tentativo})" if e.tentativo > 1 else ""
    return f"{e.id:>5}  {e.stato:<9}  {e.nome}{misura}{tentativo}{decisione}\n"


async def aggiungi_se_nuova(nuova: repo.Nuova, *, force: bool) -> tuple[int | None, str | None]:
    """Mette in coda con l'impronta di adesso; se la stessa impronta c'è già, avvisa (#871).

    Ritorna (id in coda o ``None`` se non messa, avviso). Con ``force`` la mette
    lo stesso: rifare una misura identica è lecito, ma va voluto."""
    impronta, documento = await lab_fingerprint.current(
        nuova.comando, nuova.hazard, nuova.parametri, nuova.argomenti
    )
    avviso = duplicate_warning(impronta, await repo.runs_with_fingerprint(impronta))
    if avviso and not force:
        return None, avviso
    nuovo = await repo.aggiungi(replace(nuova, fingerprint=impronta, fingerprint_inputs=documento))
    return nuovo, avviso


_ESADECIMALE = frozenset("0123456789abcdef")


def storia_chiave(chiave: str) -> dict[str, Any]:
    """Pure: ``871`` o ``#871`` è un'issue; un prefisso esadecimale (≥ 8) un'impronta."""
    testo = chiave.strip().lower().removeprefix("#")
    if testo.isdigit() and len(testo) < 8:
        return {"issue": int(testo)}
    if len(testo) >= 8 and set(testo) <= _ESADECIMALE:
        return {"key": testo}
    raise ValueError(f"né un'issue né un'impronta (almeno 8 cifre esadecimali): {chiave}")


def _scrivi(esito: Esito) -> int:
    if esito.error:
        sys.stderr.write(esito.error.rstrip("\n") + "\n")
    if esito.message:
        sys.stdout.write(esito.message.rstrip("\n") + "\n")
    return esito.code


async def run(args: Any) -> int:
    """Le azioni di ``limen lab``."""
    if args.azione == "run":
        return await esegui(get_settings().lab)
    if args.azione == "agents":
        from limen.cli import lab_agents

        return await lab_agents.run(args)
    if args.azione == "serve":
        from limen.lab_api.app import serve

        return await serve(args.host, args.porta)
    if args.azione == "add":
        from limen.cli import lab_azioni

        esito = await _con_pool(
            lab_azioni.aggiungi(
                nome=args.nome,
                comando=args.comando,
                aoi=args.aoi,
                pericolo=args.pericolo,
                issue=args.issue,
                parametri=args.parametro,
                argomenti=args.argomento,
                descrizione=args.descrizione or "",
                priorita=args.priorita,
                dopo=args.dopo,
                force=args.force,
                actor=lab_azioni.cli_actor(),
            )
        )
        return _scrivi(esito)
    if args.azione == "history":
        try:
            chiave = storia_chiave(args.chiave)
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        righe = await _con_pool(repo.history(**chiave))
        sys.stdout.write(json.dumps(righe, ensure_ascii=False, indent=2) + "\n")
        return 0 if righe else 1
    if args.azione == "program":
        nuove = await _con_pool(accoda_programma())
        sys.stdout.write(f"Programma: {nuove} corse nuove in coda.\n")
        return 0
    if args.azione == "list":
        esperimenti = await _con_pool(repo.lista())
        sys.stdout.write("".join(_riga(e) for e in esperimenti) or "Nessun esperimento.\n")
        return 0
    if args.azione in ("cancel", "retry", "pause", "resume"):
        from limen.cli import lab_azioni

        actor = lab_azioni.cli_actor()
        if args.azione == "cancel":
            fatto = lab_azioni.annulla(args.id, actor)
        elif args.azione == "retry":
            fatto = lab_azioni.riprova(args.id, actor)
        elif args.azione == "pause":
            fatto = lab_azioni.pausa(actor, args.nota or "")
        else:
            fatto = lab_azioni.riprendi(actor, args.nota or "")
        return _scrivi(await _con_pool(fatto))
    if args.azione == "correct-event":
        from limen.cli import lab_azioni

        return _scrivi(
            await _con_pool(
                lab_azioni.correct_event(
                    args.id,
                    args.field,
                    args.value,
                    args.reason,
                    lab_azioni.cli_actor(),
                    hazard=args.hazard,
                )
            )
        )
    if args.azione == "campaign":
        from limen.cli import lab_campaign

        return await lab_campaign.run(args)
    if args.azione == "plan":
        from limen.cli import lab_plan

        return await lab_plan.run(args)
    if args.azione == "proposals":
        from limen.cli import lab_proposte

        return await lab_proposte.run(args)
    if args.azione == "propose-from-failures":
        from limen.cli import lab_errori

        return await lab_errori.run(args)
    if args.azione == "book":
        from limen.cli import lab_book

        return await lab_book.run(args)
    if args.azione == "params":
        from limen.cli import lab_params

        return await lab_params.run(args)
    if args.azione == "review":
        from limen.cli import lab_review

        return await lab_review.run(args)
    if args.azione == "decisions":
        from limen.lab_api import letture

        decisions = await _con_pool(letture.ai_decisions(args.limit))
        if args.json:
            sys.stdout.write(json.dumps(decisions, ensure_ascii=False, indent=2) + "\n")
        else:
            sys.stdout.write(
                "".join(_ai_decision_line(d) for d in decisions) or "Nessuna decisione.\n"
            )
        return 0
    if args.azione == "decide":
        from limen.cli import lab_azioni

        return _scrivi(
            await _con_pool(
                lab_azioni.decidi(
                    args.id,
                    args.decisione,
                    args.nota or "",
                    force=args.force,
                    actor=lab_azioni.cli_actor(),
                )
            )
        )
    return 2


def _ai_decision_line(d: dict[str, Any]) -> str:
    gate = {True: "gate ok", False: "gate no", None: "no gate"}[d["gate_passed"]]
    return (
        f"{d['id']:>5}  {str(d['decided_at'])[:16]}  {d['subject_kind']:<17} "
        f"{d['subject_id']:>5}  {d['decision']:<8} {d['outcome']:<9} {gate:<7} "
        f"{d['model'] or 'gate'}  {d['subject_label']}\n"
        f"       {d['rationale_it']}\n"
        + (f"       esito: {d['outcome_note']}\n" if d["outcome_note"] else "")
    )


def aggiungi_parser(sub: Any) -> None:
    lab = sub.add_parser(
        "lab", help="il laboratorio degli esperimenti: coda, corse, decisioni (#834)"
    )
    azioni = lab.add_subparsers(dest="azione", required=True)
    agg = azioni.add_parser("add", help="mette una misura in coda")
    agg.add_argument("nome")
    agg.add_argument("--command", dest="comando", default="backtest", choices=list(COMANDI))
    agg.add_argument("--aoi", help="la regione, nella variabile del comando")
    agg.add_argument("--hazard", dest="pericolo", choices=[h.value for h in HazardType])
    agg.add_argument("--issue", type=int, help="l'issue GitHub che la misura serve")
    agg.add_argument(
        "-p", "--param", dest="parametro", action="append", help="LIMEN_X=valore, ripetibile"
    )
    agg.add_argument(
        "-a",
        "--arg",
        dest="argomento",
        action="append",
        help="opzione del comando, es. --arg=--estimate (measure, measure-crop-burning)",
    )
    agg.add_argument("--description", dest="descrizione")
    agg.add_argument("--priority", dest="priorita", type=int, default=0)
    agg.add_argument(
        "--after",
        dest="dopo",
        action="append",
        help="nome di una corsa che deve finire prima, ripetibile",
    )
    agg.add_argument(
        "--force",
        action="store_true",
        help="in coda anche se la stessa impronta (misura, codice, dati) è già nel registro",
    )
    sto = azioni.add_parser(
        "history",
        help="corse, metriche e decisioni di un'issue o di un'impronta, in JSON",
    )
    sto.add_argument(
        "chiave", metavar="key", help="numero dell'issue, o prefisso dell'impronta o dell'identità"
    )
    srv = azioni.add_parser(
        "serve", help="REST e MCP (limen-lab) in sola lettura, per il container lab-api"
    )
    srv.add_argument("--host", default="0.0.0.0")
    srv.add_argument("--port", dest="porta", type=int, default=8770)
    azioni.add_parser("program", help="mette in coda le corse nuove del programma")
    azioni.add_parser("list", help="in corso, coda e risultati")
    ann = azioni.add_parser("cancel", help="toglie un esperimento dalla coda")
    ann.add_argument("id", type=int)
    rip = azioni.add_parser("retry", help="rimette in coda una corsa fallita o annullata")
    rip.add_argument("id", type=int)
    dec = azioni.add_parser(
        "decide",
        help="GO/NO-GO su un esperimento finito: lo prende il decisore AI, una persona può"
        " sempre intervenire",
    )
    dec.add_argument("id", type=int)
    dec.add_argument("decisione", choices=list(repo.DECISIONI))
    dec.add_argument("--note", dest="nota")
    dec.add_argument(
        "--force",
        action="store_true",
        help="registra anche con voci bloccanti fallite nella revisione (#877)",
    )
    dcs = azioni.add_parser(
        "decisions",
        help="le decisioni del decisore AI, con il perché e l'esito (migrazione 131)",
    )
    dcs.add_argument("--limit", type=int, default=50, help="quante, al più 200")
    dcs.add_argument("--json", action="store_true", help="in JSON, come l'API")
    azioni.add_parser("run", help="il ciclo del container limen-lab")
    pau = azioni.add_parser(
        "pause",
        help="ferma le corse nuove della coda e il planner; quella in corso finisce (#884)",
    )
    pau.add_argument("--note", dest="nota", help="il perché, nel registro delle azioni")
    res = azioni.add_parser("resume", help="toglie la pausa del laboratorio (#884)")
    res.add_argument("--note", dest="nota", help="il perché, nel registro delle azioni")
    cor = azioni.add_parser(
        "correct-event",
        help="corregge un fatto del catalogo della verità, con registro (#884)",
    )
    cor.add_argument(
        "id",
        help="una segnalazione dell'evento, <fonte>:<chiave>: stampa:stampa:<slug>, IR:<id>,"
        " cronaca:<slug>:<istat>, ems:<attivazione>:<istat>, effis:<id>, catasti:<id>",
    )
    cor.add_argument(
        "--field",
        required=True,
        choices=["occurred_at", "istat_code", "duplicate_of", "independent"],
    )
    cor.add_argument(
        "--value",
        required=True,
        help="occurred_at: ISO con fuso; istat_code: un comune dell'evento; duplicate_of:"
        " <fonte>:<chiave> dello stesso pericolo, anche di un altro registro, o '' per"
        " separarlo; independent: true/false, la fonte è o non è"
        " indipendente dalla taratura (LIMEN_TRUTH_INDEPENDENT_ONLY)",
    )
    cor.add_argument("--reason", required=True)
    cor.add_argument(
        "--hazard",
        choices=[h.value for h in HazardType],
        help="solo se lo stesso id è in più pericoli",
    )
    from limen.cli import lab_params

    lab_params.add_parser(azioni)
    from limen.cli import lab_proposte

    lab_proposte.add_parser(azioni)
    from limen.cli import lab_campaign

    lab_campaign.add_parser(azioni)
    from limen.cli import lab_plan

    lab_plan.add_parser(azioni)
    from limen.cli import lab_errori

    lab_errori.add_parser(azioni)
    from limen.cli import lab_review

    lab_review.add_parser(azioni)

    from limen.cli import lab_book

    lab_book.add_parser(azioni)

    from limen.cli import lab_agents

    lab_agents.add_parser(azioni)


__all__ = [
    "accoda_programma",
    "aggiungi_parser",
    "aggiungi_se_nuova",
    "ambiente",
    "avanzamento_da_riga",
    "esegui",
    "esegui_uno",
    "identificativo_runner",
    "leggi_parametri",
    "risorse_da_proc",
    "risultato",
    "run",
    "storia_chiave",
]
