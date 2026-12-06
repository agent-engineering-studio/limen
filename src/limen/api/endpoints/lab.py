"""Il laboratorio in sola lettura: coda, corse e risultati (#834).

Le azioni (mettere in coda, annullare, decidere) sono comandi, `limen lab`:
la mappa è pubblica e senza utenti, e qui non si scrive niente.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response

from limen.core.lab import programma as programma_lab
from limen.data.repos import esperimenti_repo

router = APIRouter(tags=["lab"])


@router.get("/api/lab/esperimenti")
async def esperimenti(
    response: Response,
    limite: int = Query(200, ge=1, le=500),
    scarto: int = Query(0, ge=0),
) -> dict[str, Any]:
    """Gli esperimenti, senza il testo dei report: in corso, in coda, finiti."""
    # La pagina li richiede ogni trenta secondi mentre una corsa avanza.
    response.headers["Cache-Control"] = "no-store"
    righe = await esperimenti_repo.lista(limite, scarto)
    return {"esperimenti": [asdict(e) for e in righe]}


@router.get("/api/lab/esperimenti/{esperimento_id}")
async def esperimento(esperimento_id: int, response: Response) -> dict[str, Any]:
    """Un esperimento con il suo report."""
    response.headers["Cache-Control"] = "no-store"
    e = await esperimenti_repo.dettaglio(esperimento_id)
    if e is None:
        raise HTTPException(status_code=404, detail="esperimento non trovato")
    return asdict(e)


@router.get("/api/lab/esperimenti/{esperimento_id}/tentativi")
async def tentativi(esperimento_id: int, response: Response) -> dict[str, Any]:
    """Le corse di un esperimento, dalla più recente: errori, risorse, commit (#871)."""
    response.headers["Cache-Control"] = "no-store"
    if await esperimenti_repo.dettaglio(esperimento_id) is None:
        raise HTTPException(status_code=404, detail="esperimento non trovato")
    righe = await esperimenti_repo.tentativi(esperimento_id)
    return {"tentativi": [asdict(t) for t in righe]}


@router.get("/api/lab/programma")
async def programma() -> dict[str, Any]:
    """Le issue di misura del laboratorio: le loro corse, o perché oggi non ne hanno.

    Le corse si legano agli esperimenti per nome; lo stato di ciascuna è nella
    lista degli esperimenti.
    """
    return programma_lab().model_dump(mode="json")
