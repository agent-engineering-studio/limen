"""L'archivio dei bollettini DPC (migrazione 139): uno per emissione, mai sovrascritto."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from datetime import date, datetime

import shapely
from dpc_radar.bulletins import Bulletin, Zone

from limen.data.db import acquire


def _impronta(geometria: shapely.Geometry) -> str:
    return hashlib.sha256(shapely.to_wkb(geometria, output_dimension=2)).hexdigest()


async def scrivi(b: Bulletin) -> bool:
    """Salva il bollettino; ``False`` se c'era già (e allora non tocca niente)."""
    forme = {_impronta(z.geometry): z.geometry for z in b.zones}
    async with acquire() as conn, conn.transaction():
        nuovo = await conn.fetchval(
            "INSERT INTO dpc_bollettini (nome, emesso, letto) VALUES ($1, $2, true)"
            " ON CONFLICT (nome) DO UPDATE SET letto = true, importato = now()"
            " WHERE NOT dpc_bollettini.letto RETURNING nome",
            b.name,
            b.issued,
        )
        if nuovo is None:
            return False
        await conn.executemany(
            "INSERT INTO dpc_zone_forme (impronta, geom) VALUES ($1, $2)"
            " ON CONFLICT (impronta) DO NOTHING",
            sorted(forme.items()),
        )
        await conn.executemany(
            "INSERT INTO dpc_bollettini_zone (bollettino, valido, zona, impronta, livello,"
            " idrogeologico, idraulico, temporali) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)"
            " ON CONFLICT DO NOTHING",
            [
                (
                    b.name,
                    z.valid,
                    z.name,
                    _impronta(z.geometry),
                    z.level,
                    z.hydrogeological,
                    z.hydraulic,
                    z.thunderstorms,
                )
                for z in b.zones
            ],
        )
    return True


async def segna_usciti(emessi: Mapping[str, datetime]) -> None:
    """Annota i bollettini usciti, prima di scaricarli: uno illeggibile non sparisce."""
    async with acquire() as conn:
        await conn.executemany(
            "INSERT INTO dpc_bollettini (nome, emesso) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            list(emessi.items()),
        )


async def presenti(nomi: Sequence[str]) -> set[str]:
    """Quali di questi bollettini sono già in archivio, letti per intero."""
    async with acquire() as conn:
        righe = await conn.fetch(
            "SELECT nome FROM dpc_bollettini WHERE letto AND nome = ANY($1::text[])", list(nomi)
        )
    return {str(r["nome"]) for r in righe}


async def del_giorno(giorno: date) -> Bulletin | None:
    """L'ultimo bollettino emesso in ``giorno`` (ora italiana).

    ``None`` se non è in archivio, anche quando ne è uscito uno dopo che non si è
    letto: quello prima non dice che cosa si sapeva alla fine del giorno.
    """
    async with acquire() as conn:
        testa = await conn.fetchrow(
            "SELECT nome, emesso, letto FROM dpc_bollettini"
            " WHERE emesso >= ($1::date)::timestamp AT TIME ZONE 'Europe/Rome'"
            "   AND emesso < ($1::date + 1)::timestamp AT TIME ZONE 'Europe/Rome'"
            " ORDER BY emesso DESC LIMIT 1",
            giorno,
        )
        if testa is None or not testa["letto"]:
            return None
        righe = await conn.fetch(
            "SELECT z.valido, z.zona, z.livello, z.idrogeologico, z.idraulico, z.temporali, f.geom"
            " FROM dpc_bollettini_zone z JOIN dpc_zone_forme f USING (impronta)"
            " WHERE z.bollettino = $1 ORDER BY z.valido, z.zona, z.impronta",
            testa["nome"],
        )
    zone = [
        Zone(
            valid=r["valido"],
            name=str(r["zona"]),
            level=int(r["livello"]),
            hydrogeological=int(r["idrogeologico"]),
            hydraulic=int(r["idraulico"]),
            thunderstorms=int(r["temporali"]),
            municipalities=(),
            geometry=r["geom"],
        )
        for r in righe
    ]
    return Bulletin(name=str(testa["nome"]), issued=testa["emesso"], zones=zone)
