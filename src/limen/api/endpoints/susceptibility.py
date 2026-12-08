"""La suscettibilità senza IFFI di una cella, sperimentale e in sola lettura (#815).

Non tocca il punteggio: legge gli strati della cella e il modello che
``limen susceptibility-validate`` ha salvato per la sua regione. Senza un
modello salvato la risposta dice ``model: null`` — non c'è niente da
confrontare, e non è un errore.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Response, status

from limen.api.dependencies import DepsDep
from limen.core.logging import get_logger
from limen.core.susceptibility_preview import model_key, preview
from limen.data.repos import susceptibility_repo

log = get_logger(__name__)

router = APIRouter(tags=["risk"])


@router.get("/api/cell/{cell_id}/susceptibility-experimental")
async def cell_susceptibility_experimental(
    cell_id: str, response: Response, deps: DepsDep
) -> dict[str, Any]:
    """La suscettibilità senza IFFI accanto alla S di produzione. Non entra nel punteggio."""
    cella = await susceptibility_repo.cell(cell_id)
    if cella is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"cella sconosciuta: {cell_id}")
    response.headers["Cache-Control"] = "public, max-age=3600"
    out: dict[str, Any] = {
        "cell_id": cell_id,
        "aoi_id": cella.aoi_id,
        "experimental": True,
        "used_in_score": False,
        "s_static": cella.s_static,
        "model": None,
    }
    try:
        model = json.loads(await deps.object_store.get(model_key(cella.aoi_id)))
    except FileNotFoundError:
        return out
    except (OSError, ValueError) as exc:
        log.warning("integration.degraded", source="susceptibility_model", error=str(exc))
        response.headers["Cache-Control"] = "no-store"
        return out
    p = preview(model, cella.factors, cella.s_static)
    out["model"] = {
        "truth": p.truth,
        "fitted_at": p.fitted_at,
        "score": p.score,
        "percentile": p.percentile,
        "s_percentile": p.s_percentile,
        "contributions": dict(p.contributions),
        "classes": dict(p.classes),
        "unknown": p.unknown,
        "auc": dict(p.auc),
    }
    return out
