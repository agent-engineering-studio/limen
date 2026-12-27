"""``limen fetch-static`` (#305): scarica ciò che manca, verifica ciò che c'è."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from limen.cli import fetch_static

_OSM = ["osm_roads.gpkg", "osm_rails.gpkg", "osm_edifici.gpkg"]


@pytest.fixture
def radice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("LIMEN_IMPERVIOUSNESS_DEST", raising=False)

    @contextlib.asynccontextmanager
    async def pool(*_a: Any) -> AsyncIterator[None]:
        yield

    @contextlib.asynccontextmanager
    async def libero() -> AsyncIterator[bool]:
        yield True

    monkeypatch.setattr(fetch_static, "lifespan_pool", pool)
    monkeypatch.setattr(fetch_static, "blocco_download", libero)
    return tmp_path


@pytest.fixture
def scaricati(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Download ed estrazioni finti: si conta chi viene chiamato."""
    chiamate: list[str] = []

    async def imperv(**_: Any) -> Path:
        dest = fetch_static._resolve_dest(None)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"tif")
        chiamate.append("imperviousness")
        return dest

    async def scarica(url: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"pbf")
        chiamate.append("pbf")

    def estrai(_pbf: Path, dest: Path, where: str) -> None:
        dest.write_text(where)
        chiamate.append(dest.name)

    monkeypatch.setattr(fetch_static, "fetch_imperviousness", imperv)
    monkeypatch.setattr(fetch_static, "_scarica", scarica)

    def estrai_edifici(_pbf: Path, dest: Path) -> None:
        dest.write_text("edifici")
        chiamate.append(dest.name)

    monkeypatch.setattr(fetch_static, "_estrai", estrai)
    monkeypatch.setattr(fetch_static, "_estrai_edifici", estrai_edifici)
    return chiamate


async def test_scarica_quello_che_manca_e_poi_niente(radice: Path, scaricati: list[str]) -> None:
    assert await fetch_static.run() == 0
    assert scaricati == ["imperviousness", "pbf", *_OSM]
    manifest = json.loads((radice / fetch_static.MANIFEST).read_text())
    assert set(manifest) == {
        "sealing/clms_imd_2018/imd_2018_100m.tif",
        "osm/osm_roads.gpkg",
        "osm/osm_rails.gpkg",
        "osm/osm_edifici.gpkg",
    }
    assert manifest["osm/osm_rails.gpkg"]["byte"] == len("railway = 'rail'")

    scaricati.clear()
    assert await fetch_static.run() == 0
    assert scaricati == []


async def test_un_file_alterato_ferma_il_comando(radice: Path, scaricati: list[str]) -> None:
    assert await fetch_static.run() == 0
    (radice / "osm" / "osm_roads.gpkg").write_text("troncato")
    scaricati.clear()
    assert await fetch_static.run() == 1
    assert scaricati == []


async def test_i_file_gia_presenti_si_registrano_senza_riscaricarli(
    radice: Path, scaricati: list[str]
) -> None:
    """Estratti prima con `scripts/osm_data.sh`: da qui in poi si verificano."""
    (radice / "osm").mkdir()
    for nome in _OSM:
        (radice / "osm" / nome).write_text("di prima")
    assert await fetch_static.run() == 0
    assert scaricati == ["imperviousness"]
    manifest = json.loads((radice / fetch_static.MANIFEST).read_text())
    assert "osm/osm_roads.gpkg" in manifest


async def test_a_chi_ha_gia_le_reti_si_aggiungono_solo_gli_edifici(
    radice: Path, scaricati: list[str]
) -> None:
    (radice / "osm").mkdir()
    for nome in fetch_static.OSM_ESTRATTI:
        (radice / "osm" / nome).write_text("di prima")
    assert await fetch_static.run() == 0
    assert scaricati == ["imperviousness", "pbf", "osm_edifici.gpkg"]


def test_gli_edifici_si_estraggono_da_punti_e_aree(tmp_path: Path) -> None:
    """Un vero file OSM, letto dal driver di GDAL: i tre tipi, e niente altro."""
    nodi = "".join(
        f'<node id="{i}" lat="{lat}" lon="{lon}" version="1">{tag}</node>'
        for i, lat, lon, tag in (
            (1, 41.0, 16.0, ""),
            (2, 41.0, 16.1, ""),
            (3, 41.1, 16.1, ""),
            (4, 41.1, 16.0, ""),
            (5, 41.05, 16.05, '<tag k="amenity" v="school"/><tag k="name" v="Dentro"/>'),
            (6, 41.5, 16.5, '<tag k="amenity" v="fire_station"/>'),
            (7, 41.6, 16.6, '<tag k="amenity" v="bar"/>'),
        )
    )
    via = (
        '<way id="9" version="1">'
        + "".join(f'<nd ref="{n}"/>' for n in (1, 2, 3, 4, 1))
        + '<tag k="amenity" v="school"/><tag k="name" v="Rossi"/></way>'
    )
    osm = tmp_path / "prova.osm"
    osm.write_text(f'<osm version="0.6">{nodi}{via}</osm>')
    dest = tmp_path / "osm_edifici.gpkg"
    fetch_static._estrai_edifici(osm, dest)
    assert [p.name for p in tmp_path.glob("*.part*")] == []

    from limen.integrations.osm.edifici import leggi

    letti = {(e.osm_type, e.osm_id, e.kind, e.name) for e in leggi(dest)}
    # Il punto «Dentro» sta nell'area della stessa scuola: si conta una volta.
    assert letti == {("way", 9, "school", "Rossi"), ("node", 6, "fire_station", None)}


def test_i_file_temporanei_di_gdal_stanno_accanto_al_pbf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Il driver OSM li scrive nella cartella di lavoro, che nel worker non è sua."""
    import pyogrio

    opzioni: dict[str, str] = {}
    monkeypatch.setattr(pyogrio, "set_gdal_config_options", opzioni.update)
    monkeypatch.setattr(pyogrio, "read_dataframe", lambda *a, **k: object())

    def scrivi(_: object, percorso: Path, **__: object) -> None:
        percorso.write_bytes(b"x")

    monkeypatch.setattr(pyogrio, "write_dataframe", scrivi)
    fetch_static._estrai(tmp_path / "i.pbf", tmp_path / "strade.gpkg", "1=1")
    assert opzioni["CPL_TMPDIR"] == str(tmp_path)
    assert (tmp_path / "strade.gpkg").exists()
