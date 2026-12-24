"""Le tile statiche della demo: l'elenco delle viste e la scrittura dei PMTiles."""

from __future__ import annotations

import gzip
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from pmtiles.reader import MmapSource, Reader, all_tiles
from pmtiles.tile import Compression, TileType

from limen.demo import tile as demo_tile

_AOI = ("it-valle-d-aosta",)
_COPERNICUS = "Copernicus Emergency Management Service"


class _Conn:
    def __init__(self, contenuto: bytes) -> None:
        self.contenuto = contenuto

    async def fetchval(self, query: str, *args: Any, **kwargs: Any) -> bytes:
        return self.contenuto

    async def execute(self, query: str, *args: Any, **kwargs: Any) -> str:
        return ""

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[None]:
        yield


def _finto(monkeypatch: pytest.MonkeyPatch, contenuto: bytes) -> None:
    @asynccontextmanager
    async def acquire() -> AsyncIterator[_Conn]:
        yield _Conn(contenuto)

    monkeypatch.setattr(demo_tile, "acquire", acquire)


def test_le_viste_coprono_pericoli_e_scadenze() -> None:
    attese = {
        f"celle_{p}_{h}"
        for p in ("landslide", "flood", "wildfire", "multi")
        for h in (0, 24, 48, 72)
    }
    assert attese | {"regioni", "comuni", "dpc", "bruciate", "divergenza"} == set(demo_tile.VISTE)


def test_copernicus_dove_c_e_l_alluvione() -> None:
    for nome, vista in demo_tile.VISTE.items():
        testo = vista.attribuzione(2026)
        atteso = "_flood_" in nome or "_multi_" in nome or nome == "comuni"
        assert (_COPERNICUS in testo) is atteso, nome
        assert testo


async def test_l_archivio_ha_intestazione_e_metadati(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _finto(monkeypatch, b"contenuto")
    scritti = await demo_tile.scrivi_tile(tmp_path, _AOI, (7, 8))
    assert {p.stem for p in scritti} == set(demo_tile.VISTE)

    with (tmp_path / "celle_flood_24.pmtiles").open("rb") as f:
        sorgente = MmapSource(f)
        lettore = Reader(sorgente)
        testata = lettore.header()
        meta = lettore.metadata()
        contenuti = [dati for _, dati in all_tiles(sorgente)]
    assert testata["tile_type"] == TileType.MVT
    assert testata["tile_compression"] == Compression.GZIP
    assert (testata["min_zoom"], testata["max_zoom"]) == (7, 8)
    assert testata["min_lon_e7"] < testata["max_lon_e7"]
    assert meta["name"] == "celle_flood_24"
    assert _COPERNICUS in meta["attribution"]
    assert meta["vector_layers"][0]["id"] == "public.v_forecast_tiles"
    assert "measured" in meta["vector_layers"][0]["fields"]
    assert {gzip.decompress(d) for d in contenuti} == {b"contenuto"}


async def test_due_esportazioni_danno_gli_stessi_byte(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _finto(monkeypatch, b"contenuto")
    await demo_tile.scrivi_tile(tmp_path / "a", _AOI, (7, 8))
    await demo_tile.scrivi_tile(tmp_path / "b", _AOI, (7, 8))
    for primo in (tmp_path / "a").iterdir():
        assert primo.read_bytes() == (tmp_path / "b" / primo.name).read_bytes()


async def test_una_vista_senza_righe_e_un_archivio_vuoto_non_un_file_che_manca(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _finto(monkeypatch, b"")
    monkeypatch.setattr(demo_tile, "ADESSO", frozenset())
    scritti = await demo_tile.scrivi_tile(tmp_path, _AOI, (7, 8))
    assert {p.stem for p in scritti} == set(demo_tile.VISTE)
    with (tmp_path / "dpc.pmtiles").open("rb") as f:
        sorgente = MmapSource(f)
        assert [gzip.decompress(d) for _, d in all_tiles(sorgente)] == [b""]


async def test_senza_celle_valutate_adesso_l_esportazione_si_ferma(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _finto(monkeypatch, b"")
    with pytest.raises(demo_tile.VistaVuotaError, match="celle_landslide_0"):
        await demo_tile.scrivi_tile(tmp_path, _AOI, (7, 8))
    assert list(tmp_path.iterdir()) == []
