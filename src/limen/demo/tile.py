"""Le tile statiche della demo: un PMTiles per vista della mappa.

Le celle escono dalle stesse funzioni SQL che serve pg_tileserv, byte per byte;
regioni, comuni, allerte, aree bruciate e divergenza si ricodificano dalle
viste con il nome di layer che pg_tileserv darebbe e le sole colonne che la SPA
legge. Ogni vista semplice si legge una volta sola in una tabella temporanea:
``v_region_tiles`` e ``v_comune_tiles`` aggregano l'intera griglia a ogni
lettura (migrazione 105), e rifarlo per ogni tile costa secondi l'una.
"""

from __future__ import annotations

import asyncio
import gzip
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer

from limen.config.catalogo_dati import carica_catalogo
from limen.core.logging import get_logger
from limen.data.db import acquire
from limen.integrations.dem.terrain_tiles import riquadro_aoi, tile_del_riquadro
from limen.report.regioni_pdf import attribuzione_copernicus

log = get_logger(__name__)

_scrittore_pmtiles: Any = Writer

PARALLELE = 4
#: Il bordo che ``ST_AsMVTGeom`` tiene attorno alla tile: 256 unità su 4096.
_MARGINE = 256 / 4096
_LETTURA_VISTA_S = 600.0

_NUM, _TESTO, _BOOL = "Number", "String", "Boolean"

_METEO = (
    "Meteo: Open-Meteo.com, dati © {anno} ECMWF (CC BY 4.0). ECMWF non risponde di errori "
    "od omissioni nei dati: «ECMWF does not accept any liability whatsoever for any error "
    "or omission in the data»"
)
_FRANE = "ISPRA IdroGEO — mosaico PAI ({pai}) e inventario IFFI (CC BY-SA 4.0)"
_IDRAULICA = "ISPRA pericolosità idraulica (CC BY-SA 4.0)"
_RADAR = "DPC radar (CC BY-SA 4.0)"
_ISTAT = "Confini: ISTAT (CC BY 4.0)"


@dataclass(frozen=True, slots=True)
class Vista:
    #: Il nome del layer dentro la tile: il ``source-layer`` della SPA.
    layer: str
    #: Celle: la query di una tile. Altre viste: la ``SELECT`` delle righe.
    sql: str
    campi: Mapping[str, str]
    fonti: tuple[str, ...]
    #: ``None`` ⇒ lo zoom delle celle chiesto a :func:`scrivi_tile`.
    zoom: tuple[int, int] | None = None
    copernicus: bool = False
    #: Vuoto per le celle; per le altre l'ordine stabile degli elementi.
    ordine: tuple[str, ...] = ()
    parametri: tuple[object, ...] = ()

    def attribuzione(self, anno: int) -> str:
        # La licenza del mosaico cambia con la versione scelta.
        pai = next(v.licenza for v in carica_catalogo().voci if v.id == "pai_frana")
        parti = [fonte.format(anno=anno, pai=pai) for fonte in self.fonti]
        if self.copernicus:
            parti.insert(0, attribuzione_copernicus(anno))
        return " · ".join(parti)


_CAMPI_ADESSO = MappingProxyType(
    {"cell_id": _TESTO, "risk_score": _NUM, "risk_level": _TESTO, "measured": _BOOL}
)
_CAMPI_PREVISIONE = MappingProxyType(
    {
        **_CAMPI_ADESSO,
        "worst_level": _TESTO,
        "worst_hazard": _TESTO,
        "target_at": _TESTO,
    }
)
_CAMPI_MULTI = MappingProxyType(
    {
        "cell_id": _TESTO,
        "worst_hazard": _TESTO,
        "worst_level": _TESTO,
        "worst_score": _NUM,
        "measured": _BOOL,
        "hazards_scored": _NUM,
        "hazards_at_high": _TESTO,
        "unmeasured_hazards": _TESTO,
    }
)

_FONTI_CELLE: Mapping[str, tuple[str, ...]] = {
    "landslide": (_METEO, _FRANE),
    "flood": (_METEO, _IDRAULICA, _RADAR),
    "wildfire": (_METEO,),
    "multi": (_METEO, _FRANE, _IDRAULICA, _RADAR),
}


def _celle() -> dict[str, Vista]:
    viste: dict[str, Vista] = {}
    for pericolo, fonti in _FONTI_CELLE.items():
        multi = pericolo == "multi"
        copernicus = pericolo in ("flood", "multi")
        viste[f"celle_{pericolo}_0"] = Vista(
            layer="public.v_multi_hazard" if multi else "public.v_risk_tiles",
            sql="SELECT multi_hazard_at($1, $2, $3)"
            if multi
            else "SELECT risk_at($1, $2, $3, 0, $4::hazard_type)",
            campi=_CAMPI_MULTI if multi else _CAMPI_ADESSO,
            fonti=fonti,
            copernicus=copernicus,
            parametri=() if multi else (pericolo,),
        )
        for ore in (24, 48, 72):
            viste[f"celle_{pericolo}_{ore}"] = Vista(
                layer="public.v_forecast_tiles",
                sql="SELECT forecast_at($1, $2, $3, $4, $5)",
                campi=_CAMPI_PREVISIONE,
                fonti=fonti,
                copernicus=copernicus,
                parametri=(ore, None if multi else pericolo),
            )
    return viste


VISTE: dict[str, Vista] = {
    **_celle(),
    "regioni": Vista(
        layer="public.v_region_tiles",
        sql="SELECT aoi_id, name, risk_level, measured, geom FROM v_region_tiles",
        campi={"aoi_id": _TESTO, "name": _TESTO, "risk_level": _TESTO, "measured": _BOOL},
        fonti=(_METEO, _FRANE, _ISTAT),
        zoom=(0, 8),
        ordine=("aoi_id",),
    ),
    # La classe del comune è la peggiore fra i pericoli, alluvione compresa.
    "comuni": Vista(
        layer="public.v_comune_tiles",
        sql=(
            "SELECT istat_code, name, worst_hazard::text AS worst_hazard, worst_class, "
            "n_alert, measured, unmeasured_hazards, geom FROM v_comune_tiles"
        ),
        campi={
            "istat_code": _TESTO,
            "name": _TESTO,
            "worst_hazard": _TESTO,
            "worst_class": _TESTO,
            "n_alert": _NUM,
            "measured": _BOOL,
            "unmeasured_hazards": _TESTO,
        },
        fonti=(_METEO, _FRANE, _IDRAULICA, _RADAR, _ISTAT),
        zoom=(6, 10),
        copernicus=True,
        ordine=("istat_code",),
    ),
    "dpc": Vista(
        layer="public.v_dpc_allerte_oggi",
        sql="SELECT zona, livello, geom FROM v_dpc_allerte_oggi",
        campi={"zona": _TESTO, "livello": _NUM},
        fonti=("Dipartimento della Protezione Civile, bollettino di criticità (CC BY 4.0)",),
        zoom=(4, 9),
        ordine=("zona",),
    ),
    "bruciate": Vista(
        layer="public.v_fire_perimeters",
        sql="SELECT fire_date, area_ha, geom FROM v_fire_perimeters",
        campi={"fire_date": _TESTO, "area_ha": _NUM},
        fonti=("EFFIS, European Forest Fire Information System",),
        zoom=(6, 10),
        ordine=("fire_date", "area_ha"),
    ),
    "divergenza": Vista(
        layer="public.v_shadow_divergence_tiles",
        sql="SELECT cell_id, divergence::float8 AS divergence, geom FROM v_shadow_divergence_tiles",
        campi={"cell_id": _TESTO, "divergence": _NUM},
        fonti=(_METEO, _FRANE),
        ordine=("cell_id",),
    ),
}

#: Le celle di adesso: vuote, sulla mappa sembrerebbero calma.
ADESSO = frozenset(nome for nome in VISTE if nome.startswith("celle_") and nome.endswith("_0"))


class VistaVuotaError(RuntimeError):
    """Una vista che deve avere celle non ne ha nessuna."""


Tile = tuple[int, int, int, int]
Lettore = Callable[[int, int, int], Awaitable[bytes | None]]


def _tile(
    riquadri: Sequence[tuple[float, float, float, float]], zoom: tuple[int, int]
) -> list[Tile]:
    """``(tile_id, z, x, y)`` dell'unione dei riquadri, nell'ordine del PMTiles."""
    return sorted(
        {
            (zxy_to_tileid(z, x, y), z, x, y)
            for riquadro in riquadri
            for z in range(zoom[0], zoom[1] + 1)
            for x, y in tile_del_riquadro(z, riquadro)
        }
    )


async def _archivio(
    percorso: Path,
    nome: str,
    vista: Vista,
    tile: Sequence[Tile],
    riquadri: Sequence[tuple[float, float, float, float]],
    leggi: Lettore,
    insieme: int,
) -> int:
    """Scrive l'archivio (atomico) e torna il numero di tile con un contenuto.

    Senza righe si scrive una sola tile vuota, perché il formato non ammette un
    archivio vuoto: così un file che manca è sempre un guasto. Se è vuoto il
    bollettino della Protezione Civile, lo dice il manifest.
    Le celle di adesso invece non possono mancare.
    """
    zoom_min, zoom_max = min(t[1] for t in tile), max(t[1] for t in tile)
    lon0 = min(r[0] for r in riquadri)
    lat0 = min(r[1] for r in riquadri)
    lon1 = max(r[2] for r in riquadri)
    lat1 = max(r[3] for r in riquadri)
    provvisorio = percorso.with_suffix(".pmtiles.tmp")
    scritte = 0
    with provvisorio.open("wb") as f:
        # pmtiles non ha annotazioni, e mypy --strict rifiuta le chiamate non tipate.
        writer: Any = _scrittore_pmtiles(f)
        for inizio in range(0, len(tile), insieme):
            blocco = tile[inizio : inizio + insieme]
            contenuti = await asyncio.gather(*(leggi(z, x, y) for _, z, x, y in blocco))
            for (tile_id, *_), contenuto in zip(blocco, contenuti, strict=True):
                if contenuto:
                    writer.write_tile(tile_id, gzip.compress(contenuto, mtime=0))
                    scritte += 1
        if not scritte and nome in ADESSO:
            provvisorio.unlink()
            raise VistaVuotaError(f"{nome}: nessuna cella valutata adesso, niente fotografia")
        if not scritte:
            writer.write_tile(tile[0][0], gzip.compress(b"", mtime=0))
        writer.finalize(
            {
                "tile_type": TileType.MVT,
                "tile_compression": Compression.GZIP,
                "min_lon_e7": int(lon0 * 1e7),
                "min_lat_e7": int(lat0 * 1e7),
                "max_lon_e7": int(lon1 * 1e7),
                "max_lat_e7": int(lat1 * 1e7),
                "center_zoom": zoom_min,
                "center_lon_e7": int((lon0 + lon1) / 2 * 1e7),
                "center_lat_e7": int((lat0 + lat1) / 2 * 1e7),
            },
            {
                "name": nome,
                "attribution": vista.attribuzione(datetime.now(UTC).year),
                "vector_layers": [
                    {
                        "id": vista.layer,
                        "fields": dict(vista.campi),
                        "minzoom": zoom_min,
                        "maxzoom": zoom_max,
                    }
                ],
            },
        )
    provvisorio.replace(percorso)
    return scritte


async def _da_funzione(
    percorso: Path,
    nome: str,
    vista: Vista,
    tile: Sequence[Tile],
    riquadri: Sequence[tuple[float, float, float, float]],
) -> int:
    async def leggi(z: int, x: int, y: int) -> bytes | None:
        async with acquire() as conn:
            contenuto: bytes | None = await conn.fetchval(vista.sql, z, x, y, *vista.parametri)
        return contenuto

    return await _archivio(percorso, nome, vista, tile, riquadri, leggi, PARALLELE)


async def _da_vista(
    percorso: Path,
    nome: str,
    vista: Vista,
    tile: Sequence[Tile],
    riquadri: Sequence[tuple[float, float, float, float]],
) -> int:
    colonne = ", ".join(f"r.{c}" for c in vista.campi)
    ordine = ", ".join(f"t.{c}" for c in (*vista.ordine, "geom"))
    query = f"""
        SELECT ST_AsMVT(t.*, $4::text, 4096, 'geom' ORDER BY {ordine})
        FROM (
            SELECT {colonne}, ST_AsMVTGeom(r.geom, ST_TileEnvelope($1, $2, $3)) AS geom
            FROM limen_demo_tile r
            WHERE r.geom && ST_TileEnvelope($1, $2, $3, margin => {_MARGINE})
        ) t
    """
    async with acquire() as conn, conn.transaction():
        await conn.execute(
            f"""
            CREATE TEMP TABLE limen_demo_tile ON COMMIT DROP AS
            SELECT {colonne}, ST_Transform(r.geom, 3857) AS geom FROM ({vista.sql}) r
            """,
            timeout=_LETTURA_VISTA_S,
        )
        await conn.execute("CREATE INDEX ON limen_demo_tile USING gist (geom)")

        async def leggi(z: int, x: int, y: int) -> bytes | None:
            contenuto: bytes | None = await conn.fetchval(query, z, x, y, vista.layer)
            return contenuto

        # Una connessione sola: la tabella temporanea non si vede dalle altre.
        return await _archivio(percorso, nome, vista, tile, riquadri, leggi, 1)


async def scrivi_tile(uscita: Path, aoi: Sequence[str], zoom: tuple[int, int]) -> list[Path]:
    """Scrive ``uscita/<nome>.pmtiles`` per ogni vista.

    Le tile coprono i riquadri delle ``aoi`` chieste, l'Italia se è vuota;
    ``zoom`` è quello delle celle e della divergenza.
    """
    riquadri = [riquadro_aoi(a) for a in aoi] or [riquadro_aoi(None)]
    uscita.mkdir(parents=True, exist_ok=True)
    scritti: list[Path] = []
    for nome, vista in VISTE.items():
        percorso = uscita / f"{nome}.pmtiles"
        tile = _tile(riquadri, vista.zoom or zoom)
        scrittore = _da_vista if vista.ordine else _da_funzione
        scritte = await scrittore(percorso, nome, vista, tile, riquadri)
        if not scritte:
            log.warning("demo.tile.vuota", vista=nome)
        log.info("demo.tile.scritta", vista=nome, tile=scritte, byte=percorso.stat().st_size)
        scritti.append(percorso)
    return scritti
