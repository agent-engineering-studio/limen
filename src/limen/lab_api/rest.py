"""Il laboratorio in sola lettura via REST (#834, #866).

Le azioni (mettere in coda, annullare, decidere) sono comandi, ``limen lab``:
la mappa è pubblica e senza utenti, e qui non si scrive niente. Lo montano sia
l'API (per la pagina ``#/laboratorio``) sia il container ``lab-api``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse

from limen.lab_api import letture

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
    return {"esperimenti": await letture.esperimenti(limite, scarto)}


@router.get("/api/lab/esperimenti/{esperimento_id}")
async def esperimento(esperimento_id: int, response: Response) -> dict[str, Any]:
    """Un esperimento con il suo report."""
    response.headers["Cache-Control"] = "no-store"
    e = await letture.esperimento(esperimento_id)
    if e is None:
        raise HTTPException(status_code=404, detail="esperimento non trovato")
    return e


@router.get("/api/lab/esperimenti/{esperimento_id}/report", response_class=PlainTextResponse)
async def report(esperimento_id: int) -> PlainTextResponse:
    """Il report di un esperimento finito, in Markdown da scaricare (#834)."""
    e = await letture.esperimento(esperimento_id)
    if e is None or not e.get("report"):
        raise HTTPException(status_code=404, detail="report non disponibile")
    return PlainTextResponse(
        e["report"],
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'inline; filename="esperimento-{esperimento_id}.md"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/lab/esperimenti/{esperimento_id}/tentativi")
async def tentativi(esperimento_id: int, response: Response) -> dict[str, Any]:
    """Le corse di un esperimento, dalla più recente: errori, risorse, commit (#871)."""
    response.headers["Cache-Control"] = "no-store"
    righe = await letture.tentativi(esperimento_id)
    if righe is None:
        raise HTTPException(status_code=404, detail="esperimento non trovato")
    return {"tentativi": righe}


@router.get("/api/lab/programma")
async def programma() -> dict[str, Any]:
    """Le issue di misura del laboratorio: le loro corse, o perché oggi non ne hanno.

    Le corse si legano agli esperimenti per nome; lo stato di ciascuna è nella
    lista degli esperimenti.
    """
    return letture.programma()


@router.get("/api/lab/benchmark")
async def benchmark(response: Response, limite: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    """I benchmark champion-challenger (#826), dal più recente, con le metriche."""
    response.headers["Cache-Control"] = "no-store"
    return {"benchmark": await letture.benchmark(limite)}


@router.get("/api/lab/calibrazioni")
async def calibrazioni() -> dict[str, Any]:
    """I numeri regolabili in vigore per pericolo, con l'impronta del loro YAML."""
    return letture.calibrazioni()


@router.get("/api/lab/applicazioni")
async def applicazioni() -> dict[str, Any]:
    """Il registro dei parametri applicati dal laboratorio (#880)."""
    return await letture.applicazioni()


@router.get("/api/lab/stato")
async def stato(response: Response) -> dict[str, Any]:
    """Coda e corse, salute del laboratorio, planner di oggi contro i tetti (#879)."""
    response.headers["Cache-Control"] = "no-store"
    return await letture.stato()


@router.get("/api/lab/storia")
async def storia(
    response: Response,
    issue: int | None = Query(None, ge=1),
    impronta: str | None = Query(None, pattern="^[0-9a-fA-F]{6,64}$"),
) -> dict[str, Any]:
    """Gli esperimenti di un'issue o di un'impronta, con tentativi e decisioni (#871, #879).

    Serve uno dei due; l'impronta è un prefisso esadecimale di almeno sei cifre."""
    if (issue is None) == (impronta is None):
        raise HTTPException(status_code=422, detail="serve issue oppure impronta, uno dei due")
    response.headers["Cache-Control"] = "no-store"
    return {
        "issue": issue,
        "impronta": impronta,
        "esperimenti": await letture.storia(issue=issue, impronta=impronta),
    }


@router.get("/api/lab/ai-decisions")
async def ai_decisions(
    response: Response, limit: int = Query(50, ge=1, le=letture.AI_DECISIONS_MAX)
) -> dict[str, Any]:
    """Le decisioni del decisore AI del laboratorio, dalla più recente, con perché ed esito."""
    response.headers["Cache-Control"] = "no-store"
    return {"decisions": await letture.ai_decisions(limit)}
