"""Le foto satellitari salvate nell'object store: una scheda e i file per serie."""

from __future__ import annotations

from pydantic import ValidationError

from limen.core.logging import get_logger
from limen.core.satellite_images import FILE, ID_SERIE, Serie
from limen.data.object_store import ObjectStore

log = get_logger(__name__)

RADICE = "satellite_images"


def _chiave(serie: str, nome: str) -> str:
    if not ID_SERIE.match(serie) or not (nome == "manifest.json" or FILE.match(nome)):
        raise FileNotFoundError(f"{serie}/{nome}")
    return f"{RADICE}/{serie}/{nome}"


async def leggi(store: ObjectStore, serie: str) -> Serie | None:
    try:
        return Serie.model_validate_json(await store.get(_chiave(serie, "manifest.json")))
    except FileNotFoundError:
        return None


async def elenca(store: ObjectStore) -> list[Serie]:
    """Le serie salvate, dall'evento più recente. Una scheda rovinata non ferma le altre."""
    chiavi = [k for k in await store.list(f"{RADICE}/") if k.endswith("/manifest.json")]
    serie = []
    for k in chiavi:
        try:
            serie.append(Serie.model_validate_json(await store.get(k)))
        except (FileNotFoundError, ValidationError) as exc:
            log.warning("satellite_images.scheda_illeggibile", scheda=k, error=str(exc))
    return sorted(serie, key=lambda s: (s.event_at, s.id), reverse=True)


async def salva(store: ObjectStore, serie: Serie) -> None:
    await store.put(
        _chiave(serie.id, "manifest.json"),
        serie.model_dump_json().encode(),
        content_type="application/json",
    )


async def salva_foto(store: ObjectStore, serie: str, nome: str, dati: bytes) -> None:
    await store.put(_chiave(serie, nome), dati, content_type="image/webp")


async def togli_superate(store: ObjectStore, serie: Serie) -> None:
    """Toglie i file che la scheda appena salvata non nomina più."""
    tenute = {f.file for f in serie.images} | {"manifest.json"}
    for k in await store.list(f"{RADICE}/{serie.id}/"):
        if k.rsplit("/", 1)[-1] not in tenute:
            await store.delete(k)


async def prova_scrittura(store: ObjectStore) -> None:
    """Un archivio non scrivibile si scopre prima di spendere unità."""
    chiave = f"{RADICE}/prova-scrittura"
    await store.put(chiave, b"ok")
    await store.delete(chiave)


async def leggi_foto(store: ObjectStore, serie: str, nome: str) -> bytes:
    if nome == "manifest.json":
        raise FileNotFoundError(nome)
    return await store.get(_chiave(serie, nome))


async def sfoltisci(store: ObjectStore, conserva: int) -> list[str]:
    """Cancella le serie più vecchie oltre ``conserva``: prima la scheda, così
    un'interruzione non lascia una serie che punta a foto già tolte."""
    vecchie = sorted(await elenca(store), key=lambda s: s.created_at, reverse=True)[conserva:]
    for s in vecchie:
        chiavi = await store.list(f"{RADICE}/{s.id}/")
        for k in sorted(chiavi, key=lambda k: not k.endswith("manifest.json")):
            await store.delete(k)
    return [s.id for s in vecchie]
