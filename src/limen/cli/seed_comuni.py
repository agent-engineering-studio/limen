"""``limen seed-municipalities`` — import ISTAT comune boundaries into the operational
DB and tag every grid cell with its comune (static, idempotent).

Reads the boundaries once from the GeoServer PostGIS (GEOSERVER_SOURCE__DB_DSN);
nothing queries that DB in the hot path afterwards. Comuni whose centroid falls
outside every seeded AOI are skipped (keeps the table to seeded regions).
"""

from __future__ import annotations

import asyncpg

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.data.db import acquire, lifespan_pool
from limen.data.migrate import run_migrations

log = get_logger(__name__)


def demojibake(name: str) -> str:
    """Ripara un nome doppiamente codificato, lascia stare gli altri (#143).

    Gli shapefile ISTAT sono in ISO-8859-1. Caricati dichiarando UTF-8, i due
    byte di «ì» diventano due caratteri e il comune si chiama «StalettÃ¬».
    Succede nel PostGIS di GeoServer, a monte di noi, e da lì arriverebbe
    intatto fino alla colonna della dashboard.

    Il giro inverso fallisce sui nomi già corretti — «ì» in LATIN1 è il solo
    byte EC, che non è UTF-8 valido — quindi la riparazione è sicura da
    applicare a tutti e ripetibile senza danno.
    """
    try:
        return name.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name


_SRC_SQL = """
SELECT pro_com_t::text AS istat_code, comune AS name,
       ST_AsBinary(ST_Multi(ST_Force2D(ST_Transform(geom, 4326)))) AS wkb
FROM "{schema}".com01012023_g
WHERE geom IS NOT NULL
"""


#: Su 312.000 celle i 30 s del pool non bastano (#405).
_TIMEOUT_S = 1800.0


async def run() -> int:
    settings = get_settings()
    dsn, schema = settings.geoserver_source.sorgente(settings.db)

    src = await asyncpg.connect(dsn)
    try:
        rows = await src.fetch(_SRC_SQL.format(schema=schema))
    except asyncpg.UndefinedTableError:
        # Confini non ancora scaricati: la pagina di installazione lo dice, e
        # l'elaborazione dopo un altro download non deve risultare fallita.
        log.warning("integration.degraded", op="missing_table", source="seed_comuni", schema=schema)
        return 0
    finally:
        await src.close()

    tagged = 0
    async with lifespan_pool():
        await run_migrations()
        inserted = 0
        async with acquire() as conn, conn.transaction():
            for r in rows:
                # aoi_id via spatial containment against seeded AOIs; skip
                # comuni outside every seeded region.
                res = await conn.execute(
                    """
                    INSERT INTO comuni (istat_code, name, aoi_id, geom)
                    SELECT $1, $2, a.id, ST_SetSRID(ST_GeomFromWKB($3), 4326)
                    FROM aoi a
                    WHERE ST_Contains(
                        a.geom, ST_PointOnSurface(ST_SetSRID(ST_GeomFromWKB($3), 4326)))
                    LIMIT 1
                    ON CONFLICT (istat_code) DO UPDATE
                        SET name = EXCLUDED.name, aoi_id = EXCLUDED.aoi_id,
                            geom = EXCLUDED.geom
                    """,
                    r["istat_code"],
                    demojibake(r["name"]),
                    r["wkb"],
                )
                if res.split()[-1] == "1":
                    inserted += 1
            # Tag cells (static): comune contains cell centroid.
            await conn.execute(
                """
                INSERT INTO cell_comune (cell_id, istat_code)
                SELECT g.id, c.istat_code
                FROM grid_cells g
                JOIN comuni c ON ST_Contains(c.geom, g.centroid)
                ON CONFLICT (cell_id) DO UPDATE SET istat_code = EXCLUDED.istat_code
                """,
                timeout=_TIMEOUT_S,
            )
            tagged = await conn.fetchval("SELECT COUNT(*) FROM cell_comune")
            # I comuni troppo piccoli per contenere il centro di una cella
            # leggono quelle che intersecano (#152).
            await conn.execute("SELECT refresh_cell_comune_extra()", timeout=_TIMEOUT_S)
        async with acquire() as conn:
            # refresh_mv_comune_risk() directly, not the latest-risk chain:
            # that one debounces to once per 5 minutes, so right after a sweep
            # this first-time population would silently do nothing. The
            # comune view is what this command actually needs populated.
            # First-time population blows past the pool's default command
            # timeout; give it room.
            rc = await conn.fetchval("SELECT refresh_mv_comune_risk()", timeout=600)
    log.info("cli.seed_comuni.done", comuni=inserted, cells_tagged=tagged, refresh=rc)
    return 0


def main() -> int:
    import asyncio

    return asyncio.run(run())


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
