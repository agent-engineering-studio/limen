"""``limen glofas-canary`` — l'EWDS accetta ancora la richiesta della produzione? (#808)

Una richiesta minima, ogni giorno: la stessa che `glofas_previsione` fa per
la previsione di portata per nodo (`cems-glofas-forecast`, corsa di
controllo, sette giorni d'anticipo, ``glofas_ewds.forecast_request``) ma su un
riquadro piccolo intorno al Po (``canary`` in ``config/glofas_skill.yaml``),
per la corsa di ieri, già pubblicata a qualunque ora. Poi la legge come la
legge la produzione (``ensemble_members``): variabile ``dis24``, dimensioni
note, un valore nella cella del nodo.

Dal 10/12/2026 GloFAS v5 cambia la forma delle richieste (variabili
rinominate, l'opzione «Timespan»): il controllo dice il giorno in cui la
richiesta di produzione smette di passare, invece di scoprirlo da una mappa
fluviale tornata su Open-Meteo. ``LIMEN_GLOFAS_CANARY_FORM=v5`` prova la
forma nuova (``ewds_glofas.FORME``) prima di cambiare la produzione.

Esito nelle metriche (``outcome``): ``GO`` (accettata e letta), ``NO-GO``
(rifiutata o illeggibile: la forma o il formato sono cambiati, con il testo
dell'errore EWDS), ``INCONCLUSIVE`` (coda piena, rete, servizio giù: non dice
niente sulla forma). Esce 0 con il report in tutti e tre i casi; 2 senza
chiave EWDS.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import glofas_ewds
import numpy as np
from glofas_ewds import CONTROL, FORECAST_DATASET, Retriever, ensemble_members, forecast_request

from limen.cli import provenienza
from limen.config.settings import get_settings
from limen.core import glofas_skill as gs
from limen.core.logging import get_logger
from limen.integrations.copernicus import ewds_glofas

log = get_logger(__name__)


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


def check(client: Retriever, request: dict[str, Any], node: tuple[float, float]) -> dict[str, Any]:
    """Manda la richiesta e legge il file; ``{"outcome": …}`` con i dettagli."""
    with tempfile.TemporaryDirectory(prefix="limen-glofas-canary-") as tmp:
        target = Path(tmp) / "canary.nc"
        try:
            client.retrieve(FORECAST_DATASET, request, str(target))
        except Exception as exc:
            text = f"{type(exc).__name__}: {str(exc)[:500]}"
            outcome = "INCONCLUSIVE" if ewds_glofas.transitorio(exc) else "NO-GO"
            return {"outcome": outcome, "stage": "request", "error": text}
        try:
            members = ensemble_members(target, [node])
        except Exception as exc:
            return {
                "outcome": "NO-GO",
                "stage": "read",
                "error": f"{type(exc).__name__}: {str(exc)[:500]}",
            }
    values = members.get(node)
    if values is None:
        return {"outcome": "NO-GO", "stage": "read", "error": "nessun valore nella cella del nodo"}
    shape = list(np.atleast_2d(values).shape)
    finite = values[np.isfinite(values)]
    return {
        "outcome": "GO",
        "stage": "read",
        "members_leads": shape,
        "peak_m3s": round(float(finite.max()), 2) if finite.size else None,
    }


async def run(now: datetime | None = None, client: Retriever | None = None) -> int:
    now = now or datetime.now(UTC)
    cfg = gs.config()
    form_name = os.getenv("LIMEN_GLOFAS_CANARY_FORM", "").strip() or "v4"
    form = ewds_glofas.FORME.get(form_name)
    if form is None:
        log.error("glofas_canary.not_runnable", reason=f"forma non nota: {form_name}")
        return 2
    if client is None:
        copernicus = get_settings().copernicus
        if copernicus.ewds_key is None or not copernicus.attivo:
            log.error("glofas_canary.manca_chiave", hint="imposta COPERNICUS__EWDS_KEY")
            return 2
        client = ewds_glofas.nuovo_client(
            copernicus.ewds_url, copernicus.ewds_key.get_secret_value()
        )
    run_day = now.date() - timedelta(days=1)
    base = forecast_request(run_day, area=cfg.canary.area, product=CONTROL)
    request = form.adatta(FORECAST_DATASET, base)
    # Una richiesta piccola: niente timeout, che la lascerebbe nella coda
    # dell'account condiviso con la produzione.
    result = await asyncio.to_thread(check, client, request, cfg.canary.node)
    doc: dict[str, Any] = {
        **result,
        "run": run_day.isoformat(),
        "form": form.nome,
        "dataset": FORECAST_DATASET,
        "request": request,
        "glofas_ewds": glofas_ewds.__version__,
        # Sotto `gate`: l'esito lo decide il decisore AI (`lab_review.declares_gate`).
        "gate": {"outcome": result["outcome"]},
    }
    verdict = {
        "GO": "la richiesta della produzione è accettata e il file si legge",
        "NO-GO": "la richiesta o il file non sono più quelli che la produzione si aspetta",
        "INCONCLUSIVE": "l'EWDS non ha risposto per un motivo che non riguarda la forma",
    }[result["outcome"]]
    lines = [
        "# Compatibilità GloFAS: la forma delle richieste EWDS (#808)",
        "",
        f"**{result['outcome']}**: {verdict}.",
        "",
        f"Corsa del {run_day.isoformat()}, `{FORECAST_DATASET}`, forma «{form.nome}», "
        f"riquadro {list(cfg.canary.area)}, nodo {list(cfg.canary.node)}.",
    ]
    if "error" in result:
        lines += ["", f"Errore ({result['stage']}): `{result['error']}`"]
    else:
        lines += [
            "",
            f"Membri per anticipi: {result['members_leads']}; "
            f"picco previsto {result['peak_m3s']} m³/s.",
        ]
    lines += ["", "Richiesta:", "", "```json", json.dumps(request, indent=2), "```", ""]
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"glofas_canary_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", "\n".join(lines))
    log.info("glofas_canary.done", outcome=result["outcome"], report=str(report))
    return 0
