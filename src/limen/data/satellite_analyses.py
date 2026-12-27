"""Le analisi satellitari nell'object store: una scheda per analisi."""

from __future__ import annotations

from pydantic import ValidationError

from limen.core.logging import get_logger
from limen.core.satellite_analysis import ID_ANALISI, Analisi
from limen.data.object_store import ObjectStore

log = get_logger(__name__)

RADICE = "satellite_analyses"


def _chiave(analisi: str) -> str:
    if not ID_ANALISI.match(analisi):
        raise FileNotFoundError(analisi)
    return f"{RADICE}/{analisi}.json"


async def salva(store: ObjectStore, analisi: Analisi) -> None:
    await store.put(
        _chiave(analisi.id), analisi.model_dump_json().encode(), content_type="application/json"
    )


async def elenca(store: ObjectStore) -> list[Analisi]:
    """Dalla richiesta più recente. Una scheda rovinata non ferma le altre."""
    out = []
    for k in await store.list(f"{RADICE}/"):
        try:
            out.append(Analisi.model_validate_json(await store.get(k)))
        except (FileNotFoundError, ValidationError) as exc:
            log.warning("satellite_analysis.scheda_illeggibile", scheda=k, error=str(exc))
    return sorted(out, key=lambda a: a.started_at, reverse=True)
