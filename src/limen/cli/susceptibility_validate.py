"""``limen susceptibility-validate`` — la suscettibilità senza IFFI contro S (#815).

Su una regione dove IFFI c'è, stima il modello a rapporto di frequenza di
limen-core (pendenza, litologia, uso del suolo, TWI; niente densità IFFI)
con la validazione incrociata a blocchi spaziali, e lo confronta sulle
stesse pieghe con la S di produzione e con la densità IFFI da sola: AUC con
intervallo bootstrap per blocchi, curva ROC, correlazione di rango, accordo
fra le classi.

Variabili:

* ``LIMEN_SUSCEPTIBILITY_AOI``           — la regione (obbligatoria);
* ``LIMEN_SUSCEPTIBILITY_TRUTH``         — ``iffi`` (default) o ``events``;
* ``LIMEN_SUSCEPTIBILITY_BLOCK_M``       — lato dei blocchi in metri (5000);
* ``LIMEN_SUSCEPTIBILITY_FOLDS``         — pieghe (5);
* ``LIMEN_SUSCEPTIBILITY_BUFFER_BLOCKS`` — margine tolto dall'addestramento (1);
* ``LIMEN_SUSCEPTIBILITY_PRIOR``         — celle di contrazione dei rapporti (1);
* ``LIMEN_SUSCEPTIBILITY_RESAMPLES``     — ricampionamenti del bootstrap (1000);
* ``LIMEN_SUSCEPTIBILITY_SEED``          — seme (0);
* ``LIMEN_SUSCEPTIBILITY_SAVE``          — ``1``: salva il modello stimato su
  tutta la regione nell'archivio oggetti, per l'anteprima della scheda cella.
  È l'unica scrittura del comando, e il laboratorio non la ammette.

Scrive in ``LIMEN_REPORTS_DIR`` il report (con la provenienza) e
``susceptibility_<aoi>_<verità>.metriche.json``. Non tocca il punteggio.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from limen.cli import provenienza
from limen.core import susceptibility_validation as sv
from limen.core.logging import get_logger
from limen.core.susceptibility_preview import model_key
from limen.data.db import lifespan_pool
from limen.data.object_store import build_object_store
from limen.data.repos import susceptibility_repo

log = get_logger(__name__)

PREFIX = "LIMEN_SUSCEPTIBILITY_"


def _env(name: str) -> str:
    return os.getenv(PREFIX + name, "").strip()


def protocol_from_env() -> sv.ValidationProtocol:
    """Le manopole della misura dall'ambiente; un valore vuoto è il default."""
    d = sv.ValidationProtocol()
    return sv.ValidationProtocol(
        block_m=float(_env("BLOCK_M") or d.block_m),
        folds=int(_env("FOLDS") or d.folds),
        buffer_blocks=int(_env("BUFFER_BLOCKS") or d.buffer_blocks),
        prior=float(_env("PRIOR") or d.prior),
        resamples=int(_env("RESAMPLES") or d.resamples),
        seed=int(_env("SEED") or d.seed),
    )


async def run() -> int:
    aoi_id = _env("AOI")
    truth = _env("TRUTH") or "iffi"
    if not aoi_id:
        log.error("susceptibility_validate.parametri", error=f"serve {PREFIX}AOI")
        return 2
    if truth not in susceptibility_repo.TRUTHS:
        log.error("susceptibility_validate.parametri", error=f"verità sconosciuta: {truth}")
        return 2
    try:
        protocol = protocol_from_env()
    except ValueError as exc:
        log.error("susceptibility_validate.parametri", error=str(exc))
        return 2
    async with lifespan_pool():
        if await susceptibility_repo.iffi_count(aoi_id) == 0:
            log.error("susceptibility_validate.senza_iffi", aoi=aoi_id)
            return 1
        rows = await susceptibility_repo.cells(aoi_id, truth)
    if not rows:
        log.error("susceptibility_validate.vuota", aoi=aoi_id)
        return 1
    try:
        validation = sv.validate(rows, protocol)
    except ValueError as exc:
        log.error("susceptibility_validate.non_misurabile", aoi=aoi_id, error=str(exc))
        return 1

    cartella = Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))
    cartella.mkdir(parents=True, exist_ok=True)
    nome = f"susceptibility_{aoi_id}_{truth}"
    (cartella / f"{nome}.metriche.json").write_text(
        json.dumps(sv.metrics(validation, aoi_id=aoi_id, truth=truth), indent=2) + "\n",
        encoding="utf-8",
    )
    report = provenienza.scrivi_report(
        cartella / f"{nome}.md", sv.markdown(validation, aoi_id=aoi_id, truth=truth)
    )
    if _env("SAVE") == "1":
        model = sv.preview_model(
            rows,
            validation,
            aoi_id=aoi_id,
            truth=truth,
            fitted_at=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        await build_object_store().put(
            model_key(aoi_id),
            json.dumps(model).encode("utf-8"),
            content_type="application/json",
        )
        log.info("susceptibility_validate.saved", aoi=aoi_id, key=model_key(aoi_id))
    log.info(
        "susceptibility_validate.done",
        report=str(report),
        aoi=aoi_id,
        truth=truth,
        **{f"auc_{k}": i.auc for k, i in validation.auc.items()},
    )
    return 0
