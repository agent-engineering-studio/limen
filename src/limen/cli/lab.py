"""``limen lab`` — il laboratorio degli esperimenti (#834).

    limen lab aggiungi "C9 Liguria +24 h" --aoi it-liguria \\
        -p LIMEN_BACKTEST_START=2024-02-03T00:00Z -p LIMEN_BACKTEST_END=2024-12-31T23:00Z \\
        -p LIMEN_BACKTEST_PIOGGIA=emessa -p LIMEN_BACKTEST_ANTICIPO=24
    limen lab lista
    limen lab annulla 12
    limen lab decidi 12 NO-GO --nota "carico 31 %, sopra il 10 %"
    limen lab esegui          # il container limen-lab: la coda, una corsa alla volta

Ogni esperimento è un ``limen backtest`` in un processo figlio, con le sue
variabili ``LIMEN_BACKTEST_*`` e una cartella propria per report, metriche e
log. Il figlio scrive i log in JSON; il runner ne legge le righe
``backtest.avanzamento`` e le porta nel database, dove la pagina
``#/laboratorio`` le mostra mentre la corsa avanza.

Il laboratorio misura e basta. ``LIMEN_BACKTEST_SFIDANTE`` non è ammesso,
perché quel backtest scrive il tag ``promoted`` di MLflow, e la promozione è
una decisione umana. Anche ``decidi`` è un comando, e nessuna metrica la scrive
da sola.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from collections import deque
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from limen.config.settings import LabSettings, get_settings
from limen.core.logging import get_logger
from limen.data.repos import esperimenti_repo as repo

log = get_logger(__name__)

PREFISSO_AMMESSO = "LIMEN_BACKTEST_"

#: Ammesse per prefisso ma non nel laboratorio: lo sfidante promuove (vedi sopra).
VIETATE = frozenset({"LIMEN_BACKTEST_SFIDANTE"})

#: Quante righe finali dell'output finiscono nell'errore di una corsa fallita.
RIGHE_ERRORE = 30


class ParametriNonValidiError(ValueError):
    """Un parametro che il laboratorio non passa al backtest."""


def valida_parametri(parametri: Mapping[str, str]) -> dict[str, str]:
    """Solo variabili ``LIMEN_BACKTEST_*``, e una sola regione.

    Una regione per esperimento: le metriche di una riga sono quelle di un
    report. Un confronto fra regioni sono più righe.
    """
    fuori = sorted(k for k in parametri if not k.startswith(PREFISSO_AMMESSO) or k in VIETATE)
    if fuori:
        raise ParametriNonValidiError(f"parametri non ammessi nel laboratorio: {', '.join(fuori)}")
    aoi = parametri.get("LIMEN_BACKTEST_AOI", "").strip()
    if not aoi or "," in aoi:
        raise ParametriNonValidiError("serve LIMEN_BACKTEST_AOI con una sola regione")
    return dict(parametri)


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
    if nome.startswith(("backtest.", "openmeteo.snapshot")):
        return {"fase": nome}
    return None


def risultato(cartella: Path) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    """Metriche, report e provenienza della corsa, dalla sua cartella.

    Solleva ``FileNotFoundError`` se il backtest è uscito senza report: una
    corsa senza numeri non è finita.
    """
    metriche = sorted(cartella.glob("*.metriche.json"))
    if len(metriche) != 1:
        raise FileNotFoundError(f"attese le metriche di un report, trovate {len(metriche)}")
    base = metriche[0].name.removesuffix(".metriche.json")
    report = cartella / f"{base}.md"
    gemello = cartella / f"{base}.provenienza.json"
    prov = json.loads(gemello.read_text(encoding="utf-8")) if gemello.exists() else None
    return (
        json.loads(metriche[0].read_text(encoding="utf-8")),
        report.read_text(encoding="utf-8"),
        prov,
    )


def ambiente(
    base: Mapping[str, str], parametri: Mapping[str, str], cartella: Path
) -> dict[str, str]:
    """Pure: l'ambiente del figlio. I log in JSON, perché il runner li legge.

    Le ``LIMEN_BACKTEST_*`` del processo non passano: le sole sono quelle della
    riga. Una ``LIMEN_BACKTEST_SFIDANTE`` rimasta nella shell trasformerebbe
    ogni corsa in un backtest che promuove, e una ``_START`` ereditata
    cambierebbe la misura senza comparire fra i parametri mostrati.
    """
    return {
        **{k: v for k, v in base.items() if not k.startswith(PREFISSO_AMMESSO)},
        **parametri,
        "LOG_JSON": "true",
        "LIMEN_REPORTS_DIR": str(cartella),
    }


async def esegui_uno(esperimento: repo.Esperimento, cfg: LabSettings) -> str:
    """Una corsa: il figlio, l'avanzamento nel database, l'esito. Ritorna lo stato."""
    try:
        parametri = valida_parametri(esperimento.parametri)
    except ParametriNonValidiError as exc:
        await repo.chiudi(esperimento.id, stato="fallito", errore=str(exc))
        return "fallito"
    cartella = cfg.cartella / str(esperimento.id)
    cartella.mkdir(parents=True, exist_ok=True)
    for vecchio in cartella.glob("*"):
        if vecchio.is_file():
            vecchio.unlink()
    figlio = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "limen.cli.main",
        esperimento.comando,
        env=ambiente(os.environ, parametri, cartella),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    coda: deque[str] = deque(maxlen=RIGHE_ERRORE)
    ultimo_scritto = 0.0
    stato_corrente: dict[str, Any] = {}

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
                adesso = time.monotonic()
                if adesso - ultimo_scritto >= cfg.avanzamento_secondi:
                    ultimo_scritto = adesso
                    stato_corrente["aggiornato"] = datetime.now(UTC).isoformat()
                    await repo.avanza(esperimento.id, stato_corrente)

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
        )
        return "fallito"
    except asyncio.CancelledError:
        figlio.kill()
        raise

    if figlio.returncode != 0:
        await repo.chiudi(
            esperimento.id,
            stato="fallito",
            errore=f"uscito con {figlio.returncode}\n" + "\n".join(coda),
        )
        return "fallito"
    try:
        metriche, report, prov = risultato(cartella)
    except (FileNotFoundError, ValueError) as exc:
        await repo.chiudi(esperimento.id, stato="fallito", errore=f"{exc}\n" + "\n".join(coda))
        return "fallito"
    await repo.chiudi(
        esperimento.id, stato="finito", metriche=metriche, report=report, provenienza=prov
    )
    return "finito"


async def esegui(cfg: LabSettings) -> int:
    """Il ciclo del container: la coda, una corsa alla volta, finché non lo fermano."""
    from limen.cli.worker import _wait_for_schema
    from limen.data.db import close_pool, init_pool

    settings = get_settings()
    await init_pool(settings.db)
    try:
        if not await _wait_for_schema():
            log.error("lab.schema.mancante")
            return 1
        persi = await repo.interrotti()
        if persi:
            log.warning("lab.interrotti", esperimenti=persi)
        log.info("lab.avviato", cartella=str(cfg.cartella))
        while True:
            esperimento = await repo.prendi_prossimo()
            if esperimento is None:
                await asyncio.sleep(cfg.intervallo_secondi)
                continue
            log.info("lab.esperimento.inizio", id=esperimento.id, nome=esperimento.nome)
            try:
                stato = await esegui_uno(esperimento, cfg)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("lab.esperimento.errore", id=esperimento.id)
                await repo.chiudi(esperimento.id, stato="fallito", errore=repr(exc))
                stato = "fallito"
            log.info("lab.esperimento.fine", id=esperimento.id, stato=stato)
    finally:
        await close_pool()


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
    return f"{e.id:>5}  {e.stato:<9}  {e.nome}{misura}{decisione}\n"


async def run(args: Any) -> int:
    """Le azioni di ``limen lab``."""
    if args.azione == "esegui":
        return await esegui(get_settings().lab)
    if args.azione == "aggiungi":
        try:
            parametri = leggi_parametri(args.parametro or [])
            if args.aoi:
                parametri["LIMEN_BACKTEST_AOI"] = args.aoi
            parametri = valida_parametri(parametri)
        except ParametriNonValidiError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        nuovo = await _con_pool(
            repo.aggiungi(
                nome=args.nome,
                hazard=args.pericolo,
                comando="backtest",
                parametri=parametri,
                descrizione=args.descrizione or "",
                priorita=args.priorita,
            )
        )
        sys.stdout.write(f"In coda: esperimento {nuovo}.\n")
        return 0
    if args.azione == "lista":
        esperimenti = await _con_pool(repo.lista())
        sys.stdout.write("".join(_riga(e) for e in esperimenti) or "Nessun esperimento.\n")
        return 0
    if args.azione == "annulla":
        fatto = await _con_pool(repo.annulla(args.id))
        sys.stdout.write("Annullato.\n" if fatto else "Non è in coda: niente da annullare.\n")
        return 0 if fatto else 1
    if args.azione == "decidi":
        fatto = await _con_pool(repo.decidi(args.id, args.decisione, args.nota or ""))
        sys.stdout.write("Decisione registrata.\n" if fatto else "Non è un esperimento finito.\n")
        return 0 if fatto else 1
    return 2


def aggiungi_parser(sub: Any) -> None:
    lab = sub.add_parser(
        "lab", help="il laboratorio degli esperimenti: coda, corse, decisioni (#834)"
    )
    azioni = lab.add_subparsers(dest="azione", required=True)
    agg = azioni.add_parser("aggiungi", help="mette un backtest in coda")
    agg.add_argument("nome")
    agg.add_argument("--aoi", help="la regione (LIMEN_BACKTEST_AOI)")
    agg.add_argument("--pericolo", default="landslide", choices=["landslide"])
    agg.add_argument(
        "-p", "--parametro", action="append", help="LIMEN_BACKTEST_X=valore, ripetibile"
    )
    agg.add_argument("--descrizione")
    agg.add_argument("--priorita", type=int, default=0)
    azioni.add_parser("lista", help="in corso, coda e risultati")
    ann = azioni.add_parser("annulla", help="toglie un esperimento dalla coda")
    ann.add_argument("id", type=int)
    dec = azioni.add_parser("decidi", help="la decisione umana su un esperimento finito")
    dec.add_argument("id", type=int)
    dec.add_argument("decisione", choices=list(repo.DECISIONI))
    dec.add_argument("--nota")
    azioni.add_parser("esegui", help="il ciclo del container limen-lab")


__all__ = [
    "ParametriNonValidiError",
    "aggiungi_parser",
    "ambiente",
    "avanzamento_da_riga",
    "esegui",
    "esegui_uno",
    "leggi_parametri",
    "risultato",
    "run",
    "valida_parametri",
]
