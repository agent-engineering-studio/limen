"""Scuole, ospedali e caserme dei vigili del fuoco da OSM a ``osm_edifici`` (#1127).

Il file (``LIMEN_OSM_EDIFICI``) lo scrivono ``limen fetch-static`` o
``scripts/osm_data.sh``: un GeoPackage con due strati, ``aree`` (i
``multipolygons`` del driver OSM di GDAL) e ``punti`` (i suoi ``points``, dove
``amenity`` sta dentro ``other_tags``).

Dati © OpenStreetMap contributors, ODbL.
"""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shapely import STRtree, make_valid
from shapely.geometry import Point

from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.data.repos.dataset_versions_repo import content_hash, record

log = get_logger(__name__)

OSM_EDIFICI_ENV = "LIMEN_OSM_EDIFICI"
TIPI = ("school", "hospital", "fire_station")

_AMENITY = re.compile(r'"amenity"=>"([^"]*)"')


@dataclass(frozen=True, slots=True)
class Edificio:
    osm_type: str
    osm_id: int
    kind: str
    name: str | None
    geom: Point


def _testo(valore: Any) -> str | None:
    return valore if isinstance(valore, str) and valore.strip() else None


def leggi(path: Path) -> list[Edificio]:
    """Gli edifici del file: ogni area al suo interno, e i punti che nessuna
    area dello stesso tipo contiene già."""
    import geopandas as gpd

    aree = gpd.read_file(path, layer="aree")
    punti = gpd.read_file(path, layer="punti")

    out: list[Edificio] = []
    doppi = 0
    poligoni: dict[str, list[Any]] = {t: [] for t in TIPI}
    for r in aree.itertuples(index=False):
        if r.amenity not in TIPI or r.geometry is None or r.geometry.is_empty:
            continue
        geom = r.geometry if r.geometry.is_valid else make_valid(r.geometry)
        poligoni[r.amenity].append(geom)
        # Il driver mette in `osm_way_id` le vie chiuse, in `osm_id` le relazioni.
        via = _testo(r.osm_way_id)
        out.append(
            Edificio(
                "way" if via else "relation",
                int(via or r.osm_id),
                r.amenity,
                _testo(r.name),
                geom.representative_point(),
            )
        )

    alberi = {t: STRtree(g) for t, g in poligoni.items()}
    for r in punti.itertuples(index=False):
        trovato = _AMENITY.search(_testo(r.other_tags) or "")
        if trovato is None or trovato[1] not in TIPI or r.geometry is None:
            continue
        if len(alberi[trovato[1]].query(r.geometry, predicate="intersects")):
            doppi += 1
            continue
        out.append(Edificio("node", int(r.osm_id), trovato[1], _testo(r.name), r.geometry))
    log.info("osm.edifici.letti", aree=len(aree), punti=len(punti), punti_in_area=doppi)
    return out


def _illeggibile(file: Path, exc: Exception) -> None:
    log.warning(
        "osm.edifici.read_failed", path=str(file), error=str(exc), error_type=type(exc).__name__
    )


async def sync_osm_edifici(*, path: Path | str | None = None) -> int:
    """Sostituisce il contenuto di ``osm_edifici``; le righe scritte.

    Senza file, o con un file illeggibile o vuoto, resta ciò che c'era.
    """
    scelto = path if path is not None else os.environ.get(OSM_EDIFICI_ENV)
    if not scelto:
        log.info("osm.edifici.skip", hint=f"set {OSM_EDIFICI_ENV} to enable this step")
        return 0
    file = Path(scelto)
    if not file.exists():
        log.warning("osm.edifici.file_missing", path=str(file))
        return 0
    try:
        versione = content_hash(await asyncio.to_thread(file.read_bytes))
    except OSError as exc:
        _illeggibile(file, exc)
        return 0
    async with acquire() as conn:
        presente = await conn.fetchval(
            "SELECT v.version FROM osm_edifici e "
            "JOIN dataset_versions v ON v.id = e.dataset_version_id LIMIT 1"
        )
    if presente == versione:
        log.info("osm.edifici.skip_same_version", version=versione[:12])
        return 0
    try:
        edifici = await asyncio.to_thread(leggi, file)
    except Exception as exc:
        _illeggibile(file, exc)
        return 0
    if not edifici:
        log.warning("osm.edifici.empty", path=str(file))
        return 0
    per_tipo = {t: sum(e.kind == t for e in edifici) for t in TIPI}
    version_id = await record(
        source="osm", dataset="edifici", version=versione, metadata={"per_tipo": per_tipo}
    )
    async with acquire() as conn, conn.transaction():
        # Due caricamenti insieme scriverebbero le stesse chiavi.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('osm_edifici'))")
        await conn.execute("DELETE FROM osm_edifici")
        await conn.executemany(
            "INSERT INTO osm_edifici (osm_type, osm_id, kind, name, geom, dataset_version_id) "
            "VALUES ($1, $2, $3, $4, $5, $6)",
            [(e.osm_type, e.osm_id, e.kind, e.name, e.geom, version_id) for e in edifici],
        )
    log.info("osm.edifici.done", **per_tipo)
    return len(edifici)


__all__ = ["OSM_EDIFICI_ENV", "TIPI", "Edificio", "leggi", "sync_osm_edifici"]
