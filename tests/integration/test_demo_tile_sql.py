"""Le tile statiche contro PostGIS: stessi byte del tile server, «non misurato» compreso."""

from __future__ import annotations

import gzip
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pmtiles.reader import MmapSource, Reader, all_tiles

from limen.cli.seed import run as run_seed
from limen.data.db import acquire
from limen.demo.tile import VISTE, scrivi_tile
from tests.conftest import SEED_SMALL_AOI

_ZOOM = (7, 10)


def _varint(b: bytes, i: int) -> tuple[int, int]:
    n = spostamento = 0
    while True:
        n |= (b[i] & 0x7F) << spostamento
        i += 1
        if not b[i - 1] & 0x80:
            return n, i
        spostamento += 7


def _campi(b: bytes) -> Iterator[tuple[int, Any]]:
    i = 0
    while i < len(b):
        chiave, i = _varint(b, i)
        tipo = chiave & 7
        if tipo == 0:
            valore: Any
            valore, i = _varint(b, i)
        elif tipo == 2:
            n, i = _varint(b, i)
            valore, i = b[i : i + n], i + n
        else:
            n = 8 if tipo == 1 else 4
            valore, i = b[i : i + n], i + n
        yield chiave >> 3, valore


def _valore(b: bytes) -> Any:
    ((campo, v),) = _campi(b)
    if campo == 1:
        return v.decode()
    if campo == 2:
        return struct.unpack("<f", v)[0]
    if campo == 3:
        return struct.unpack("<d", v)[0]
    if campo == 6:
        return (v >> 1) ^ -(v & 1)
    return bool(v) if campo == 7 else v


def _decodifica(mvt: bytes) -> dict[str, list[dict[str, Any]]]:
    """Il minimo del formato MVT: layer, chiavi, valori e attributi per elemento."""
    layer: dict[str, list[dict[str, Any]]] = {}
    for campo, corpo in _campi(mvt):
        assert campo == 3
        parti = list(_campi(corpo))
        nome = next(v for c, v in parti if c == 1).decode()
        chiavi = [v.decode() for c, v in parti if c == 3]
        valori = [_valore(v) for c, v in parti if c == 4]
        elementi = []
        for _, elemento in (p for p in parti if p[0] == 2):
            etichette = dict(_campi(elemento)).get(2, b"")
            indici = []
            i = 0
            while i < len(etichette):
                n, i = _varint(etichette, i)
                indici.append(n)
            elementi.append(
                {chiavi[k]: valori[v] for k, v in zip(indici[::2], indici[1::2], strict=True)}
            )
        layer[nome] = elementi
    return layer


def _tile(percorso: Path) -> dict[tuple[int, int, int], bytes]:
    with percorso.open("rb") as f:
        sorgente = MmapSource(f)
        return {zxy: gzip.decompress(d) for zxy, d in all_tiles(sorgente)}


def _elementi(percorso: Path, layer: str) -> list[dict[str, Any]]:
    return [e for dati in _tile(percorso).values() for e in _decodifica(dati)[layer]]


async def _semina() -> tuple[str, str]:
    """Una cella moderata, una non misurata e una riga per ogni vista."""
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        misurata, muta = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 2", SEED_SMALL_AOI
            )
        ]
        for cella, punteggio, classe, misurato in (
            (misurata, 0.5, "Moderate", True),
            (muta, 0.0, "None", False),
        ):
            for pericolo in ("landslide", "flood", "wildfire"):
                await conn.execute(
                    """
                    INSERT INTO latest_risk (cell_id, hazard_type, score, class, horizon,
                                             pipeline_version, computed_at, factors, explanation,
                                             history_at, measured)
                    VALUES ($1, $2, $3, $4, '24h', 'test', '2026-12-24T07:00Z',
                            '{}'::jsonb, '{}'::jsonb, '2026-12-24T07:00Z', $5)
                    """,
                    cella,
                    pericolo,
                    punteggio,
                    classe,
                    misurato,
                )
                for orizzonte in (24, 48, 72):
                    await conn.execute(
                        """
                        INSERT INTO latest_forecast (cell_id, hazard_type, horizon_h, score, class,
                                                     run_at, target_at, measured)
                        VALUES ($1, $2, $3, $4, $5, '2026-12-24T02:00Z', '2026-12-25T02:00Z', $6)
                        """,
                        cella,
                        pericolo,
                        orizzonte,
                        punteggio,
                        classe,
                        misurato,
                    )
        quadrato = "ST_Multi(ST_Envelope((SELECT geom FROM grid_cells WHERE id = $1)))"
        await conn.execute(
            f"INSERT INTO comuni (istat_code, name, aoi_id, geom) "
            f"VALUES ('007003', 'Aosta', $2, {quadrato}) ON CONFLICT (istat_code) DO NOTHING",
            muta,
            SEED_SMALL_AOI,
        )
        await conn.execute(
            "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, '007003') "
            "ON CONFLICT (cell_id) DO NOTHING",
            muta,
        )
        await conn.execute("REFRESH MATERIALIZED VIEW mv_comune_risk")
        await conn.execute(
            f"""
            INSERT INTO dpc_allerte (valido, zona, bollettino, emesso, livello, idrogeologico,
                                     idraulico, temporali, geom)
            VALUES ((now() AT TIME ZONE 'Europe/Rome')::date, 'VdAo-A', 'test', now(),
                    1, 1, 0, 0, {quadrato})
            ON CONFLICT (valido, zona) DO NOTHING
            """,
            misurata,
        )
        await conn.execute(
            f"""
            INSERT INTO fire_perimeters (id, layer, fire_date, area_ha, geom)
            VALUES ('demo-1', 'ms:modis.ba.poly', '2026-08-01', 42.5, {quadrato})
            ON CONFLICT (layer, id) DO NOTHING
            """,
            misurata,
        )
        await conn.execute(
            """
            INSERT INTO risk_assessments (cell_id, hazard_type, horizon, score, class,
                                          pipeline_version)
            VALUES ($1, 'landslide', '24h', 0.5, 'Moderate', 'test')
            """,
            misurata,
        )
        await conn.execute(
            """
            INSERT INTO model_runs (cell_id, hazard_type, model_uri, model_version, role,
                                    probability, risk_class, valuation_time)
            VALUES ($1, 'landslide', 'test', '1', 'challenger', 0.7, 'High', now())
            """,
            misurata,
        )
    return misurata, muta


async def test_le_tile_statiche(reset_db: None, pg_pool: object, tmp_path: Path) -> None:
    misurata, muta = await _semina()
    scritti = await scrivi_tile(tmp_path, [SEED_SMALL_AOI], _ZOOM)
    assert {p.stem for p in scritti} == set(VISTE)
    for percorso in scritti:
        tile = _tile(percorso)
        print(f"{percorso.stem}: {len(tile)} tile, {percorso.stat().st_size} byte")

    # Le stesse domande fatte al database, come le farebbe il tile server.
    for nome, query in (
        ("celle_flood_0", "SELECT risk_at($1, $2, $3, 0, 'flood'::hazard_type)"),
        ("celle_wildfire_48", "SELECT forecast_at($1, $2, $3, 48, 'wildfire')"),
        ("celle_multi_24", "SELECT forecast_at($1, $2, $3, 24, NULL)"),
        ("celle_multi_0", "SELECT multi_hazard_at($1, $2, $3)"),
    ):
        async with acquire() as conn:
            for zxy, dati in _tile(tmp_path / f"{nome}.pmtiles").items():
                assert dati == await conn.fetchval(query, *zxy), (nome, zxy)

    # «Non misurato» resta un attributo della cella, in ogni archivio di celle.
    for nome, vista in VISTE.items():
        if not nome.startswith("celle_"):
            continue
        celle = _elementi(tmp_path / f"{nome}.pmtiles", vista.layer)
        assert {c["measured"] for c in celle if c["cell_id"] == muta} == {False}, nome
        assert {c["measured"] for c in celle if c["cell_id"] == misurata} == {True}, nome

    for nome, vista in VISTE.items():
        attributi = {k for e in _elementi(tmp_path / f"{nome}.pmtiles", vista.layer) for k in e}
        assert attributi <= set(vista.campi), nome
        if not nome.startswith("celle_"):
            assert attributi == set(vista.campi), nome

    comuni = _elementi(tmp_path / "comuni.pmtiles", "public.v_comune_tiles")
    assert {(c["istat_code"], c["measured"]) for c in comuni} == {("007003", False)}
    # Nessun pericolo misurato ⇒ tutti e tre in elenco.
    assert {frozenset(c["unmeasured_hazards"].split(",")) for c in comuni} == {
        frozenset({"landslide", "flood", "wildfire"})
    }
    regioni = _tile(tmp_path / "regioni.pmtiles")
    assert {z for z, _, _ in regioni} == set(range(9))
    with (tmp_path / "divergenza.pmtiles").open("rb") as f:
        testata = Reader(MmapSource(f)).header()
    assert (testata["min_zoom"], testata["max_zoom"]) == _ZOOM
