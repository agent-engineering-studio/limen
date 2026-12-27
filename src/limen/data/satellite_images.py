"""Le foto satellitari salvate nell'object store: una scheda e i file per serie."""

from __future__ import annotations

from limen.core.satellite_images import FILE, ID_SERIE, Serie
from limen.data.object_store import ObjectStore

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
    """Le serie salvate, dall'evento più recente."""
    chiavi = [k for k in await store.list(f"{RADICE}/") if k.endswith("/manifest.json")]
    serie = [Serie.model_validate_json(await store.get(k)) for k in chiavi]
    return sorted(serie, key=lambda s: (s.event_at, s.id), reverse=True)


async def salva(store: ObjectStore, serie: Serie) -> None:
    await store.put(
        _chiave(serie.id, "manifest.json"),
        serie.model_dump_json().encode(),
        content_type="application/json",
    )


async def salva_foto(store: ObjectStore, serie: str, nome: str, dati: bytes) -> None:
    await store.put(_chiave(serie, nome), dati, content_type="image/webp")


async def leggi_foto(store: ObjectStore, serie: str, nome: str) -> bytes:
    if nome == "manifest.json":
        raise FileNotFoundError(nome)
    return await store.get(_chiave(serie, nome))


async def sfoltisci(store: ObjectStore, conserva: int) -> list[str]:
    """Cancella le serie più vecchie oltre ``conserva``; la scheda per ultima."""
    vecchie = sorted(await elenca(store), key=lambda s: s.created_at, reverse=True)[conserva:]
    for s in vecchie:
        chiavi = await store.list(f"{RADICE}/{s.id}/")
        for k in sorted(chiavi, key=lambda k: k.endswith("manifest.json")):
            await store.delete(k)
    return [s.id for s in vecchie]
