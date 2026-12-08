"""``limen lab book`` — il registro della ricerca nel libro (#881).

    limen lab book                     # docs/book/registro/ e il nav di zensical.toml
    limen lab book --check         # esce con 1 se le pagine non sono aggiornate

Legge il registro ``esperimenti`` (sola lettura), il programma del
laboratorio e le provenienze di ``docs/misure``, e scrive l'appendice
«Registro della ricerca»: un indice delle misure e una pagina per issue con
gli esperimenti decisi (:mod:`limen.core.lab_book`). Stessi record, stessi
byte: rigenerarla senza decisioni nuove non cambia niente.

Con ``LAB__BOOK_SUMMARY=true`` (spento di default) ogni pagina d'issue riceve
anche una sintesi in prosa dal ruolo ``Summarizer``, attraverso il gateway e
il tetto mensile; una sintesi che cita un numero assente dalla pagina, o una
chiamata che fallisce, si scarta e la pagina esce senza. La sintesi non è
deterministica: chi la accende accetta che rigenerare cambi quel paragrafo.
Gira dal repository (le cartelle sono relative), dove il database risponde.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from limen.core import lab_book
from limen.core.lab import programma
from limen.core.logging import get_logger

log = get_logger(__name__)

_ISTRUZIONI = (
    "Sei il redattore del registro della ricerca di Limen. Riassumi in italiano, in"
    " al massimo cinque frasi, gli esperimenti della pagina che ricevi: che cosa si è"
    " misurato, con quale esito e perché è stata presa la decisione. Non aggiungere"
    " numeri che la pagina non contiene, non arrotondarli, non trarre conclusioni che"
    " la nota della decisione non scrive. Solo prosa, niente titoli né elenchi."
)


def archived_reports(cartella: Path) -> list[lab_book.ArchivedReport]:
    """Le provenienze dei report in ``docs/misure``; quelle illeggibili si saltano."""
    out = []
    for f in sorted(cartella.glob("*.provenienza.json")):
        try:
            prov = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("lab.libro.provenienza_illeggibile", file=f.name)
            continue
        out.append(
            lab_book.ArchivedReport(
                name=f.name.removesuffix(".provenienza.json") + ".md",
                generated=str(prov.get("generato") or ""),
                commit=prov.get("commit"),
                report=prov.get("report"),
            )
        )
    return out


async def summarise(page: str) -> str | None:
    """La sintesi di una pagina, o ``None``: modello giù, budget finito, numeri inventati."""
    from limen.agents.llm_factory.base import ChatMessage
    from limen.agents.llm_factory.resolver import resolve_llm_factory

    try:
        client = resolve_llm_factory().create("Summarizer")
        testo = await client.chat(
            [
                ChatMessage(role="system", content=_ISTRUZIONI),
                ChatMessage(role="user", content=page),
            ],
            max_tokens=400,
        )
    except Exception as exc:
        log.warning("lab.libro.sintesi_saltata", error=type(exc).__name__)
        return None
    testo = testo.strip()
    if not testo or not lab_book.summary_is_grounded(testo, page):
        log.warning("lab.libro.sintesi_scartata", motivo="numeri assenti dalla pagina")
        return None
    return testo


async def build(records: list[dict[str, Any]], *, misure: Path, summary: bool) -> dict[str, str]:
    runs = [lab_book.Run.from_record(r) for r in records]
    program = programma().issue
    archive = archived_reports(misure)
    pagine = lab_book.render_book(runs, program=program, archive=archive)
    if not summary:
        return pagine
    sintesi: dict[int | None, str] = {}
    for issue in sorted({r.issue for r in runs if r.decision}, key=lambda i: (i is None, i or 0)):
        testo = await summarise(pagine[lab_book.page_name(issue)])
        if testo:
            sintesi[issue] = testo
    return lab_book.render_book(runs, program=program, archive=archive, summaries=sintesi)


def write(pagine: dict[str, str], cartella: Path, config: Path, *, check: bool) -> list[str]:
    """Scrive le pagine e il nav; ritorna i file cambiati (con ``check`` non scrive).

    Le pagine d'issue che non escono più (una decisione cancellata) si tolgono."""
    nav = lab_book.replace_nav(
        config.read_text(encoding="utf-8"), lab_book.nav_block(pagine, programma().issue)
    )
    voluti = {cartella / n: t for n, t in pagine.items()}
    voluti[config] = nav
    vecchi = [
        p for p in (sorted(cartella.glob("*.md")) if cartella.is_dir() else []) if p not in voluti
    ]
    cambiati = [
        str(p) for p, t in voluti.items() if not p.is_file() or p.read_text(encoding="utf-8") != t
    ] + [str(p) for p in vecchi]
    if check:
        return cambiati
    cartella.mkdir(parents=True, exist_ok=True)
    for p, t in voluti.items():
        if str(p) in cambiati:
            p.write_text(t, encoding="utf-8")
    for p in vecchi:
        p.unlink()
    return cambiati


async def run(args: Any) -> int:
    from limen.config.settings import get_settings
    from limen.data.db import close_pool, init_pool
    from limen.data.repos import esperimenti_repo

    await init_pool(get_settings().db)
    try:
        records = await esperimenti_repo.book_history()
        pagine = await build(
            records, misure=Path(args.misure), summary=get_settings().lab.book_summary
        )
    finally:
        await close_pool()
    try:
        cambiati = write(pagine, Path(args.cartella), Path(args.config), check=args.controlla)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        return 2
    for c in cambiati:
        sys.stdout.write(f"{'da aggiornare' if args.controlla else 'scritto'}: {c}\n")
    log.info("lab.libro.done", pagine=len(pagine), cambiati=len(cambiati))
    return 1 if args.controlla and cambiati else 0


def add_parser(lab_actions: Any) -> None:
    lb = lab_actions.add_parser(
        "book",
        help="il registro della ricerca nel libro: indice delle misure e una pagina per issue",
    )
    lb.add_argument(
        "--dir",
        dest="cartella",
        default=f"docs/book/{lab_book.CARTELLA}",
        help="dove scrivere le pagine",
    )
    lb.add_argument("--config", default="zensical.toml", help="il nav da aggiornare")
    lb.add_argument("--measures", dest="misure", default="docs/misure", help="i report archiviati")
    lb.add_argument(
        "--check",
        dest="controlla",
        action="store_true",
        help="non scrive: esce con 1 se le pagine non corrispondono al registro",
    )


__all__ = ["add_parser", "archived_reports", "build", "run", "summarise", "write"]
