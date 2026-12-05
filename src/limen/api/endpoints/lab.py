"""Il laboratorio in sola lettura: coda, corse e risultati (#834).

Le azioni (mettere in coda, annullare, decidere) sono comandi, `limen lab`:
la mappa è pubblica e senza utenti, e qui non si scrive niente.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Response

from limen.data.repos import esperimenti_repo

router = APIRouter(tags=["lab"])


@router.get("/api/lab/esperimenti")
async def esperimenti(response: Response) -> dict[str, Any]:
    """Gli esperimenti, senza il testo dei report: in corso, in coda, finiti."""
    # La pagina li richiede ogni trenta secondi mentre una corsa avanza.
    response.headers["Cache-Control"] = "no-store"
    righe = await esperimenti_repo.lista()
    return {"esperimenti": [asdict(e) for e in righe]}


@router.get("/api/lab/esperimenti/{esperimento_id}")
async def esperimento(esperimento_id: int, response: Response) -> dict[str, Any]:
    """Un esperimento con il suo report."""
    response.headers["Cache-Control"] = "no-store"
    e = await esperimenti_repo.dettaglio(esperimento_id)
    if e is None:
        raise HTTPException(status_code=404, detail="esperimento non trovato")
    return asdict(e)
