"""I pezzi dell'impronta di un esperimento, letti da codice, YAML e database (#871).

Il calcolo è puro e sta in :mod:`limen.core.lab_fingerprint`; qui si leggono
il commit, la ``model_version`` e lo sha256 dello YAML di ogni pericolo,
l'impronta del catalogo della verità e le ultime versioni di
``dataset_versions``. Un pezzo che non si legge entra come ``None`` e lo dice
il log: l'impronta non si inventa un valore, e la misura non si ferma per
questo.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from limen.cli import provenienza
from limen.core.lab_fingerprint import (
    DataSnapshot,
    EngineVersion,
    FingerprintInputs,
    fingerprint_document,
    fingerprint_of,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.data.repos import esperimenti_repo

log = get_logger(__name__)


def engine_versions() -> dict[str, EngineVersion]:
    """``model_version`` e sha256 dello YAML di ogni pericolo, come li legge il motore."""
    from limen.core.scoring.regional_thresholds import (
        hazard_thresholds_path,
        load_hazard_thresholds,
    )

    out: dict[str, EngineVersion] = {}
    for h in HazardType:
        try:
            versione: str | None = load_hazard_thresholds(h).model_version
            sha: str | None = hashlib.sha256(hazard_thresholds_path(h).read_bytes()).hexdigest()
        except (OSError, ValueError) as exc:
            log.warning("lab.fingerprint.degraded", parte="engine", hazard=h.value, errore=str(exc))
            versione, sha = None, None
        out[h.value] = EngineVersion(model_version=versione, yaml_sha256=sha)
    return out


async def catalogue_fingerprint() -> str | None:
    """L'impronta del catalogo della verità, come la calcola ``limen catalogo-verita``.

    Con il registro delle correzioni non vuoto (#884) entra anche l'impronta
    delle correzioni in vigore: una correzione ``independent`` non cambia il
    catalogo senza filtri, ma cambia quello che una misura col filtro vedrebbe.
    Con il registro vuoto l'impronta è quella di prima, byte per byte."""
    from limen.core.catalogo_verita import configurazione, impronta
    from limen.core.event_corrections import corrections_digest
    from limen.core.truth_quality import build_catalogue
    from limen.data.repos import catalogo_verita_repo

    try:
        cfg = configurazione()
        lettura = await catalogo_verita_repo.leggi()
        catalogue = impronta(
            build_catalogue(lettura.segnalazioni, cfg, corrections=lettura.corrections), cfg
        )
        if not lettura.corrections:
            return catalogue
        both = f"{catalogue}:{corrections_digest(lettura.corrections)}"
        return hashlib.sha256(both.encode("utf-8")).hexdigest()
    except Exception as exc:
        log.warning("lab.fingerprint.degraded", parte="catalogue", errore=repr(exc))
        return None


async def dataset_versions() -> dict[str, str] | None:
    try:
        return await esperimenti_repo.data_snapshot()
    except Exception as exc:
        log.warning("lab.fingerprint.degraded", parte="dataset_versions", errore=repr(exc))
        return None


async def current(
    comando: str,
    hazard: str | None,
    parametri: Mapping[str, str],
    argomenti: Sequence[str],
    *,
    inputs: Sequence[str] = (),
) -> tuple[str, dict[str, Any]]:
    """L'impronta dell'esperimento su questo codice e su questi dati, e il suo documento."""
    documento = fingerprint_document(
        FingerprintInputs(
            comando=comando,
            hazard=hazard,
            parametri=parametri,
            argomenti=argomenti,
            commit=provenienza.commit(),
            engines=engine_versions(),
            data=DataSnapshot(
                catalogue=await catalogue_fingerprint(),
                dataset_versions=await dataset_versions(),
                inputs=inputs,
            ),
        )
    )
    return fingerprint_of(documento), documento


__all__ = ["catalogue_fingerprint", "current", "dataset_versions", "engine_versions"]
