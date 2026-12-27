"""Il laboratorio in sola lettura via REST (#834, #866).

Le azioni (mettere in coda, annullare, decidere) sono comandi, ``limen lab``:
la mappa è pubblica e senza utenti, e qui non si scrive niente. Lo montano sia
l'API (per la pagina ``#/laboratorio``) sia il container ``lab-api``.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse

from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.data.repos import forecast_checks_repo
from limen.lab_api import dashboard, letture

router = APIRouter(tags=["lab"])

_CHECKS_TTL_S = 300.0
_checks: list[tuple[float, dict[str, Any]]] = []
_checks_lock = asyncio.Lock()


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


@router.get("/api/lab/today")
async def today(response: Response) -> dict[str, Any]:
    """La vista «Oggi» (#993): regola in servizio e conti per pericolo, passaggi di
    una modifica, prove in corso, eventi avvisati in anticipo mese per mese."""
    response.headers["Cache-Control"] = "no-store"
    return await letture.today()


# La dashboard `#/lab`: AI programmata, consumi, planner, campagne, territori,
# campione e sfidante, corse. In sola lettura: le decisioni le prende l'AI.


@router.get("/api/lab/ai-jobs")
async def ai_jobs(response: Response) -> dict[str, Any]:
    """I job con un modello: cosa fanno, orario, prossima e ultima corsa, modello."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.ai_jobs()


@router.get("/api/lab/ai-usage")
async def ai_usage(response: Response) -> dict[str, Any]:
    """Chiamate e token del mese per ruolo e modello, e la quota del tetto in percento.

    I token sì, i dollari no: né la spesa né il tetto."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.ai_usage()


@router.get("/api/lab/planner-sessions")
async def planner_sessions(
    response: Response, limite: int = Query(20, ge=1, le=200)
) -> dict[str, Any]:
    """Le ultime sessioni del planner, con esito, modello, conti ed errori."""
    response.headers["Cache-Control"] = "no-store"
    return {"sessions": await dashboard.planner_sessions(limite)}


@router.get("/api/lab/campaigns")
async def campaigns(response: Response, limite: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    """Le campagne a più fedeltà, dalla più recente."""
    response.headers["Cache-Control"] = "no-store"
    return {"campaigns": await dashboard.campaigns(limite)}


@router.get("/api/lab/forecast-checks")
async def forecast_checks(response: Response) -> dict[str, Any]:
    """I controlli sulle previsioni (#1048): dati attesi, stato, ultimo esito."""
    response.headers["Cache-Control"] = "no-store"
    # La pagina chiede ogni trenta secondi, i conteggi cambiano una volta al giorno.
    async with _checks_lock:
        if not _checks or time.monotonic() - _checks[0][0] > _CHECKS_TTL_S:
            _checks[:] = [(time.monotonic(), await forecast_checks_repo.statuses())]
        return _checks[0][1]


@router.get("/api/lab/scheduled-checks")
async def scheduled_checks(response: Response) -> dict[str, Any]:
    """I controlli programmati del laboratorio (#891, #870, #876): le corse del
    programma con `every`, `not_before` o prerequisiti, la prossima scadenza e
    l'ultima corsa con il suo esito (GO, NO-GO, inconclusive)."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.scheduled_checks()


@router.get("/api/lab/objectives")
async def objectives(response: Response) -> dict[str, Any]:
    """Gli obiettivi delle epiche (#345, #712, #713, #714, #850) verso cui lavora il
    laboratorio: per tappa soglia, ultimo valore ufficiale, migliore, distanza,
    stato (`not_measured`, `below`, `reached`) e data della misura."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.objectives()


@router.get("/api/lab/overview")
async def overview(response: Response) -> dict[str, Any]:
    """I conti del ciclo: eventi verificati e confrontati, proposte, corse, parametri attivi."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.overview()


@router.get("/api/lab/territory")
async def territory(response: Response, hazard: HazardType = DEFAULT_HAZARD) -> dict[str, Any]:
    """Quanto Limen conosce ogni regione per un pericolo: eventi, quota presa, caso,
    maturità 0-4 (soglie in ``config/lab_maturity.yaml``), e la curva per mese."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return await dashboard.territory(hazard)


@router.get("/api/lab/champion")
async def champion(response: Response) -> dict[str, Any]:
    """V1 contro lo sfidante ML in ombra, per pericolo, con le voci del cancello."""
    response.headers["Cache-Control"] = "public, max-age=300"
    return await dashboard.champion()


@router.get("/api/lab/ai-activity")
async def ai_activity(response: Response, giorni: int = Query(30, ge=1, le=90)) -> dict[str, Any]:
    """Token per giorno e ruolo. Solo token, mai dollari."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.ai_activity(giorni)


@router.get("/api/lab/timeline")
async def timeline(response: Response, giorni: int = Query(30, ge=1, le=90)) -> dict[str, Any]:
    """Le corse degli ultimi giorni, per la striscia: inizio, fine, stato."""
    response.headers["Cache-Control"] = "no-store"
    return await dashboard.timeline(giorni)
