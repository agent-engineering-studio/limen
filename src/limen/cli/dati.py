"""``limen data`` — la coda dei download dei dati statici (#402).

``stato`` dice a che punto è ogni voce del catalogo; ``scarica`` mette in
coda le voci chieste e il **worker** le esegue, una alla volta. Il comando non
scarica niente da sé: un download da 22 GB lanciato da un terminale muore
con il terminale, uno del worker riprende dopo un riavvio.
"""

from __future__ import annotations

import argparse
import sys

from limen.config.catalogo_dati import CatalogoDati, Livello, carica_catalogo
from limen.core.installazione import byte_stimati, mancanti, scaricabili
from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.data.migrate import run_migrations
from limen.data.repos import copertura_repo
from limen.data.repos import dati_download_repo as repo

log = get_logger(__name__)


def build_subparser(top: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    p = top.add_parser("data", help="download dei dati statici, eseguiti dal worker (#402)")
    sub = p.add_subparsers(dest="dati_command", required=True)
    sub.add_parser("status", help="a che punto è ogni voce del catalogo")
    s = sub.add_parser("download", help="mette in coda le voci; le scarica il worker")
    gruppo = s.add_mutually_exclusive_group(required=True)
    gruppo.add_argument("voci", nargs="*", default=[], metavar="ITEM")
    gruppo.add_argument(
        "--essential", dest="essenziali", action="store_true", help="le voci essenziali"
    )
    gruppo.add_argument(
        "--missing",
        dest="mancanti",
        action="store_true",
        help="le voci essenziali che mancano in almeno una regione",
    )
    gruppo.add_argument(
        "--all", dest="tutte", action="store_true", help="tutte le voci che si scaricano"
    )
    sub.add_parser("process", help="porta nelle celle i file già scaricati; lo fa il worker")


def scelte(args: argparse.Namespace, catalogo: CatalogoDati) -> list[str]:
    """Le voci da accodare. Solleva ``SystemExit`` su un id sconosciuto o derivato."""
    da_scaricare = [v for v in catalogo.voci if v.deriva_da is None]
    if args.tutte:
        return [v.id for v in da_scaricare]
    if args.essenziali:
        return [v.id for v in da_scaricare if v.livello is Livello.ESSENZIALE]
    try:
        return scaricabili(catalogo, args.voci)
    except ValueError as exc:
        raise SystemExit(f"{exc} Vedi `limen data status`.") from exc


def _peso(byte: float | None) -> str:
    if byte is None:
        return "—"
    return f"{byte / 1e6:.0f} MB" if byte < 1e9 else f"{byte / 1e9:.1f} GB"


async def stato(catalogo: CatalogoDati) -> int:
    righe = {r.voce: r for r in await repo.elenco()}
    print(f"\n  {'voce':22s} {'livello':12s} {'stato':11s} {'scaricati':>19s}  errore")
    for v in catalogo.voci:
        r = righe.get(v.id)
        if v.deriva_da is not None:
            stato_, gb, errore = "derivato", "", ""
        elif r is None:
            stato_, gb, errore = "mai chiesto", f"circa {_peso(v.peso_gb * 1e9)}", ""
        else:
            stato_, gb = r.stato, f"{_peso(r.byte_fatti)} / {_peso(r.byte_totali)}"
            errore = r.errore or ""
        print(f"  {v.id:22s} {v.livello.value:12s} {stato_:11s} {gb:>19s}  {errore}")
    if (e := righe.get(repo.ELABORAZIONE)) is not None:
        sys.stdout.write(f"\n  caricamento nelle celle: {e.stato}  {e.errore or ''}\n")
    print()
    return 0


async def essenziali_mancanti(catalogo: CatalogoDati) -> list[str]:
    copertura = await copertura_repo.leggi(catalogo)
    per_pericolo = mancanti(catalogo, totali=copertura.totali, per_regione=copertura.per_regione)
    ids = {i for voci in per_pericolo.values() for i in voci}
    return [v.id for v in catalogo.voci if v.id in ids and v.deriva_da is None]


async def run(args: argparse.Namespace) -> int:
    catalogo = carica_catalogo()
    async with lifespan_pool():
        await run_migrations()
        if args.dati_command == "status":
            return await stato(catalogo)
        if args.dati_command == "process":
            accodata = await repo.accoda([repo.ELABORAZIONE], byte_totali={})
            sys.stdout.write("In coda: lo fa il worker.\n" if accodata else "È già in corso.\n")
            return 0
        voci = await essenziali_mancanti(catalogo) if args.mancanti else scelte(args, catalogo)
        accodate = await repo.accoda(voci, byte_totali=byte_stimati(catalogo))
        gia = sorted(set(voci) - set(accodate))
        print(
            f"In coda: {', '.join(accodate) or 'nessuna'}"
            + (f". Già in corso: {', '.join(gia)}" if gia else "")
            + ".\nLe scarica il worker; `limen data status` dice a che punto sono."
        )
    return 0


__all__ = ["build_subparser", "run", "scelte"]
