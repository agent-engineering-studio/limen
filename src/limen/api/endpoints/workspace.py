"""Il dossier del workspace territoriale in PDF (#848), generato dal server.

Pubblico e in sola lettura come il resto della mappa; il contenuto lo
raccoglie e lo impagina ``core.workspace_dossier``.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Response

from limen.api.dependencies import CacheDep, SettingsDep
from limen.core import workspace_dossier

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("/dossier.pdf")
async def dossier_pdf(
    cache: CacheDep,
    settings: SettingsDep,
    istat: str = Query(
        ...,
        description=f"Codici ISTAT separati da virgole, al massimo {workspace_dossier.MAX_CODES}.",
        pattern=rf"^\d{{6}}(,\d{{6}}){{0,{workspace_dossier.MAX_CODES - 1}}}$",
    ),
) -> Response:
    adesso = datetime.now(UTC)
    pdf = await workspace_dossier.build_pdf(cache, settings, istat.split(","), now=adesso)
    if pdf is None:
        raise HTTPException(status_code=404, detail="nessun comune trovato")
    nome = f"limen-dossier-{adesso:%Y%m%d-%H%M}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{nome}"',
            "Cache-Control": "no-store",
        },
    )
