"""``limen region-text`` — i testi delle regioni scritti da Claude, dalla riga di comando.

    limen region-text list                        le regioni da raccontare, in JSON
    limen region-text context AOI PERICOLO        numeri, regole e testo deterministico
    limen region-text save AOI PERICOLO --level CLASSE --model NOME --file IT.txt [--file-en EN.txt]

Come gli strumenti MCP `tool_text_*`, senza token: chi ha la riga di comando ha
già il database. ``save`` esce con 1 e i motivi se il testo non supera i controlli.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from limen.agents import testi_regione
from limen.core.models.hazard import HazardType
from limen.data.db import lifespan_pool


def _stampa(dato: Any) -> None:
    sys.stdout.write(json.dumps(dato, ensure_ascii=False, indent=2) + "\n")


async def elenco() -> int:
    async with lifespan_pool():
        _stampa(await testi_regione.elenco())
    return 0


async def contesto(aoi_id: str, hazard: HazardType) -> int:
    async with lifespan_pool():
        dato = await testi_regione.contesto(aoi_id, hazard)
    _stampa(dato or {"errore": "regione senza una valutazione per questo pericolo"})
    return 0 if dato else 1


async def salva(
    aoi_id: str,
    hazard: HazardType,
    *,
    livello: str,
    modello: str,
    file: Path,
    file_en: Path | None,
) -> int:
    testo = file.read_text(encoding="utf-8")
    testo_en = file_en.read_text(encoding="utf-8") if file_en else ""
    async with lifespan_pool():
        try:
            await testi_regione.salva(
                aoi_id, hazard, livello=livello, testo=testo, testo_en=testo_en, modello=modello
            )
        except testi_regione.TestoRifiutatoError as exc:
            _stampa({"salvato": False, "motivi": exc.motivi})
            return 1
    _stampa({"salvato": True, "inglese": bool(testo_en.strip())})
    return 0
