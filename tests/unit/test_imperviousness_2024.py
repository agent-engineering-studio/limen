"""Il suolo sigillato 2024 da WEkEO: quale anno, quali tessere, o tutto o niente."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio
from pydantic import SecretStr
from rasterio.transform import from_origin

from limen.api.jobs import dati_download
from limen.config.settings import WekeoSettings
from limen.integrations.imperviousness import fetch, recent
from limen.integrations.wekeo import Product, TooManyError, WekeoError

BOX = (9.0, 45.0, 10.0, 46.0)


def _id(tile: str, year: str = "2024") -> str:
    return f"CLMS_NVLCC_IMD_S{year}_R100m_{tile}_03035_V01_R01"


class _Client:
    """WEkEO finto: una pagina tiene due prodotti, ogni tessera è 3x3 pixel."""

    def __init__(self, ids: list[str], broken: str = "") -> None:
        self.ids, self.broken = ids, broken
        self.searches = 0
        self.fetched: list[str] = []

    async def login(self) -> None:
        return None

    async def search(self, query: Mapping[str, Any]) -> list[Product]:
        self.searches += 1
        w, _, e, _ = query["bbox"]
        if len(self.ids) > 2 and e - w >= 1:
            raise TooManyError("più di una pagina")
        return [Product(i, "https://x", 1) for i in self.ids]

    async def fetch(self, product: Product, folder: Path) -> dict[str, Any]:
        if self.broken and self.broken in product.id:
            raise WekeoError("HTTP 503")
        self.fetched.append(product.id)
        target = folder / product.id
        target.mkdir(parents=True, exist_ok=True)
        east = 4_300_000 if "E43" in product.id else 4_300_300
        band = np.array([[0, 50, 100], [254, 255, 7], [1, 2, 3]], dtype="uint8")
        with rasterio.open(
            target / "t.tif",
            "w",
            driver="GTiff",
            width=3,
            height=3,
            count=1,
            dtype="uint8",
            crs="EPSG:3035",
            transform=from_origin(east, 2_500_000, 100, 100),
        ) as dst:
            dst.write(band, 1)
        return {"files": {"t.tif": "x", "t.xml": "y"}}


@pytest.fixture
def grid(monkeypatch: pytest.MonkeyPatch) -> None:
    async def tiles() -> tuple[set[str], recent.Box]:
        return {"E43N24", "E44N24", "E48N15"}, BOX

    monkeypatch.setattr(recent, "grid_tiles", tiles)


async def test_solo_le_tessere_delle_celle_e_un_raster_solo(tmp_path: Path, grid: None) -> None:
    client = _Client([_id("E43N24"), _id("E44N24"), _id("E10N10")])
    dest = tmp_path / "clms_imd_2024" / "imd.tif"
    assert await recent.fetch_2024(client, dest) == dest  # type: ignore[arg-type]  # client finto
    assert client.searches == 5  # la prima ricerca non sta in una pagina: si divide in quattro
    assert sorted(client.fetched) == [_id("E43N24"), _id("E44N24")]
    with rasterio.open(dest) as r:
        assert (r.crs.to_epsg(), r.res, r.nodata, r.shape) == (3035, (100.0, 100.0), 255, (3, 6))
        # 254 e 255 non sono valori del prodotto: «senza dato», mai zero.
        assert r.read(1)[1].tolist() == [255, 255, 7, 255, 255, 7]
        assert r.tags()["limen_layer"] == "clms_imd_2024"
    # Il tag vince sul nome del file.
    assert fetch.source_url(dest.rename(tmp_path / "imd_2018.tif")) == recent.SOURCE_2024
    assert not list(tmp_path.rglob("*.part"))


async def test_fra_due_revisioni_la_piu_recente(tmp_path: Path, grid: None) -> None:
    new = _id("E43N24").replace("_R01", "_R02")
    client = _Client([new, _id("E43N24")])
    await recent.fetch_2024(client, tmp_path / "imd.tif")  # type: ignore[arg-type]  # client finto
    assert client.fetched == [new]


async def test_una_tessera_che_fallisce_non_lascia_un_raster_a_meta(
    tmp_path: Path, grid: None
) -> None:
    client = _Client([_id("E43N24"), _id("E44N24")], broken="E43N24")
    dest = tmp_path / "imd.tif"
    with pytest.raises(WekeoError, match="503"):
        await recent.fetch_2024(client, dest)  # type: ignore[arg-type]  # client finto
    assert not dest.exists()
    assert client.fetched == [_id("E44N24")]  # l'altra resta per il prossimo giro


@pytest.mark.parametrize("ids", [[_id("E43N24", "2021")], [_id("E10N10")]])
async def test_mai_un_altro_anno_ne_un_raster_vuoto(
    tmp_path: Path, grid: None, ids: list[str]
) -> None:
    with pytest.raises(WekeoError):
        await recent.fetch_2024(_Client(ids), tmp_path / "imd.tif")  # type: ignore[arg-type]  # client finto
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("account", "presente", "anno"),
    [
        (False, None, "2018"),
        (True, None, "2024"),
        # Una mappa già presente resta quella: i punteggi non cambiano da soli.
        (True, "2018", "2018"),
        (False, "2024", "2024"),
    ],
)
def test_quale_anno(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    account: bool,
    presente: str | None,
    anno: str,
) -> None:
    _account(monkeypatch, account)
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.delenv(fetch.DEST_ENV, raising=False)
    path = {
        y: tmp_path / "sealing" / f"clms_imd_{y}" / f"imd_{y}_100m.tif" for y in ("2018", "2024")
    }
    if presente:
        path[presente].parent.mkdir(parents=True)
        path[presente].write_bytes(b"tif")
    assert fetch._resolve_dest(None) == path[anno]
    assert (fetch.source_url(path[anno]) == recent.SOURCE_2024) == (anno == "2024")


async def test_la_pagina_di_installazione_dice_perche(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grid: None
) -> None:
    _account(monkeypatch, True)
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.delenv(fetch.DEST_ENV, raising=False)
    monkeypatch.setattr(fetch, "Wekeo", lambda _cfg: _Client([_id("E43N24")], broken="E43"))
    with pytest.raises(dati_download.DownloadFallitoError, match="503"):
        await dati_download._impermeabilizzazione()


def _account(monkeypatch: pytest.MonkeyPatch, present: bool) -> None:
    cfg = WekeoSettings(username="u", password=SecretStr("p")) if present else WekeoSettings()

    class _Settings:
        wekeo = cfg

    monkeypatch.setattr(fetch, "get_settings", _Settings)
