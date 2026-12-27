"""L'acqua vista da GFM: classi, passaggio, giro intero e fotografia, senza rete."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds

from limen.cli import satellite_images as comando
from limen.core import satellite_images as foto
from limen.core import satellite_water as acqua
from limen.core.models.hazard import HazardType
from limen.data import satellite_images as archivio
from limen.data.object_store.filesystem import FilesystemObjectStore
from limen.integrations.copernicus import gfm

EVENTO = datetime(2023, 5, 17, tzinfo=UTC)
CFG = foto.carica_config()
AREA = foto.riquadro(12.04, 44.22, CFG.area.lato_km)
LATO = 1000
VUOTO = acqua.VUOTO


def _r(*valori: int) -> Any:
    return np.array([valori], dtype="uint8")


def test_ogni_punto_ha_la_sua_classe_e_cio_che_manca_non_e_asciutto() -> None:
    #            asciutto  allagato  escluso  fuori  abituale  acqua ignota
    classi = acqua.classifica(
        _r(0, 1, 1, VUOTO, 0, 0), _r(0, 0, 1, 0, 0, 0), _r(0, 0, 0, 0, 1, VUOTO)
    )
    assert classi.tolist() == [[1, 3, 0, 0, 2, 0]]


def test_due_scene_vale_quella_che_ha_potuto_giudicare() -> None:
    assert acqua.unisci([_r(0, 1, 3, 0), _r(1, 3, 2, 0)]).tolist() == [[1, 3, 3, 0]]


def test_i_quattro_colori_sono_diversi_e_nessuno_e_invisibile() -> None:
    rgba = acqua.colora(_r(0, 1, 2, 3), CFG.acqua)
    assert rgba.shape == (4, 1, 4)
    assert len({tuple(rgba[:3, 0, i]) for i in range(4)}) == 4
    assert (rgba[3] > 0).all()


def test_la_legenda_della_mappa_usa_gli_stessi_colori() -> None:
    ts = Path("frontend/src/lib/satellite.ts").read_text("utf-8")
    ignoto = re.search(
        r'COLORE_IGNOTO = "(#\w+)"', Path("frontend/src/lib/risk-colors.ts").read_text("utf-8")
    )
    assert ignoto is not None
    voci = re.findall(r"(\w+): \{ colore: (\S+), opacita: ([\d.]+) \}", ts)
    legenda = {
        n: (c.strip('"') if c.startswith('"') else ignoto.group(1), float(o)) for n, c, o in voci
    }
    colori = CFG.acqua.colori
    assert legenda == {
        n: (getattr(colori, n).colore, getattr(colori, n).opacita)
        for n in type(colori).model_fields
    }


def _scheda(*valori: int) -> foto.Acqua:
    return acqua.scheda(_r(*valori), "x", EVENTO + timedelta(hours=5), EVENTO, CFG)


def test_poca_area_giudicabile_non_da_mai_zero_chilometri() -> None:
    poca = _scheda(0, 0, 0, 1)
    assert (poca.status, poca.flood_km2, poca.observable_pct) == ("not_observable", None, 25.0)
    vista = _scheda(0, 0, 0, 3)
    assert (vista.status, vista.flood_km2) == ("not_observable", 100.0)
    tutta = _scheda(1, 1, 1, 2)
    assert (tutta.status, tutta.flood_km2, tutta.permanent_km2) == ("observed", 0.0, 100.0)
    assert tutta.attribution == (
        "Contains modified Copernicus Emergency Management Service information, 2023"
    )


def _geotiff(valore: int, da: float = 0.0) -> bytes:
    """Un raster sull'area: ``valore`` dalla quota ``da`` della larghezza, prima vuoto."""
    dati = np.full((1, 200, 200), valore, dtype="uint8")
    dati[:, :, : round(200 * da)] = VUOTO
    with MemoryFile() as m:
        with m.open(
            driver="GTiff",
            width=200,
            height=200,
            count=1,
            dtype="uint8",
            crs=foto.CRS_MAPPA,
            transform=from_bounds(AREA.x0, AREA.y0, AREA.x1, AREA.y1, 200, 200),
            nodata=VUOTO,
        ) as d:
            d.write(dati)
        return bytes(m.read())


@pytest.fixture()
def fonte(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SimpleNamespace]:
    m = SimpleNamespace(
        store=FilesystemObjectStore(tmp_path / "obj"),
        raster={},
        items=[],
        chiesti=[],
        giu=False,
        base=CFG.acqua.archivio,
        pagina=100,
    )

    async def rete(metodo: str, url: str, **kw: Any) -> httpx.Response:
        if m.giu:
            raise httpx.ConnectError("giù")
        m.chiesti.append(url)
        if metodo == "POST":
            corpo = kw["json"]
            m.corpo = corpo
            da = corpo.get("token", 0)
            dopo = da + m.pagina
            link = {"rel": "next", "href": "https://altrove/", "body": {**corpo, "token": dopo}}
            return httpx.Response(
                200,
                json={
                    "features": m.items[da:dopo],
                    "links": [link] if dopo < len(m.items) else [],
                },
            )
        return httpx.Response(200, content=m.raster[url])

    monkeypatch.setattr(gfm, "fetch_with_retry", rete)
    yield m


def _aggiungi(
    m: SimpleNamespace, quando: datetime, *, piena: int = 0, esclusa: int = 0, da: float = 0.0
) -> None:
    nome = quando.strftime("%Y%m%dT%H%M%S")
    pezzi = {
        "ensemble_flood_extent": _geotiff(piena, da),
        "exclusion_mask": _geotiff(esclusa, da),
        "reference_water_mask": _geotiff(0, da),
    }
    assets = {}
    for k, dati in pezzi.items():
        url = f"{m.base}{nome}/{k}.tif"
        m.raster[url] = dati
        assets[k] = {"href": url}
    m.items.append(
        {
            "id": nome,
            "properties": {"datetime": quando.isoformat().replace("+00:00", "Z")},
            "assets": assets,
        }
    )


def _giro(m: SimpleNamespace, **extra: Any) -> comando._Giro:
    campi: dict[str, Any] = {
        "hub": None,
        "store": m.store,
        "cfg": CFG,
        "area": AREA,
        "comune": comando.Comune("040012", "Forlì", "it-emilia-romagna", 12.04, 44.22),
        "hazard": HazardType.FLOOD,
        "evento": EVENTO,
        "adesso": EVENTO + timedelta(days=30),
        "gia": {},
    }
    return comando._Giro(**{**campi, **extra})


async def _acqua(m: SimpleNamespace, **extra: Any) -> foto.Acqua:
    giro = _giro(m, **extra)
    await giro.acqua()
    salvata = await archivio.leggi(m.store, giro.id)
    assert salvata is not None and salvata.water is not None
    return salvata.water


async def test_si_usa_il_primo_passaggio_che_copre_l_area(fonte: SimpleNamespace) -> None:
    _aggiungi(fonte, EVENTO + timedelta(days=1), piena=1, da=0.5)
    _aggiungi(fonte, EVENTO + timedelta(days=5), piena=1)
    _aggiungi(fonte, EVENTO + timedelta(days=6))
    vista = await _acqua(fonte)
    assert (vista.status, vista.file) == ("observed", "water_after_20230522T000000.webp")
    assert (vista.flood_km2, vista.hours_from_event) == (400.0, 120.0)
    # Le due maschere pesanti solo per il passaggio scelto, e niente dopo.
    assert sum(u.endswith("mask.tif") for u in fonte.chiesti) == 2
    assert not any("20230523" in u for u in fonte.chiesti)
    dati = await archivio.leggi_foto(fonte.store, "20230517-040012-flood", vista.file or "")
    with MemoryFile(dati) as mem, mem.open() as src:
        assert (src.width, src.height) == (LATO, LATO)
        # Tutta opaca: il WebP non tiene la trasparenza.
        assert tuple(src.read()[:3, 500, 500]) == CFG.acqua.colori.allagato.rgba[:3]


async def test_due_scene_vicine_sono_un_passaggio_solo(fonte: SimpleNamespace) -> None:
    quando = EVENTO + timedelta(days=1)
    _aggiungi(fonte, quando, da=0.5)
    _aggiungi(fonte, quando + timedelta(seconds=25), piena=1)
    vista = await _acqua(fonte)
    assert (vista.status, vista.observable_pct, vista.acquired_at) == ("observed", 100.0, quando)


async def test_una_maschera_che_copre_tutto_e_non_osservabile(fonte: SimpleNamespace) -> None:
    _aggiungi(fonte, EVENTO + timedelta(days=1), esclusa=1)
    vista = await _acqua(fonte)
    assert (vista.status, vista.flood_km2, vista.observable_pct) == ("not_observable", None, 0.0)
    assert vista.file is not None


@pytest.mark.parametrize(("giorni", "atteso"), [(3, "not_yet"), (30, "no_pass")])
async def test_nessun_passaggio_si_dice_e_non_e_nessun_allagamento(
    fonte: SimpleNamespace, giorni: int, atteso: str
) -> None:
    _aggiungi(fonte, EVENTO + timedelta(days=1), da=0.5)
    vista = await _acqua(fonte, adesso=EVENTO + timedelta(days=giorni))
    assert vista == foto.Acqua(status=atteso)


async def test_la_ricerca_segue_tutte_le_pagine(fonte: SimpleNamespace) -> None:
    fonte.pagina = 1
    _aggiungi(fonte, EVENTO + timedelta(days=1), da=0.5)
    _aggiungi(fonte, EVENTO + timedelta(days=2))
    assert (await _acqua(fonte)).status == "observed"
    assert not any("altrove" in u for u in fonte.chiesti)


async def test_un_indirizzo_fuori_dall_archivio_non_si_scarica(fonte: SimpleNamespace) -> None:
    fonte.base = "https://altrove.example/"
    _aggiungi(fonte, EVENTO + timedelta(days=1))
    assert (await _acqua(fonte)).status == "failed"
    assert fonte.chiesti == [CFG.acqua.catalogo]


async def test_se_la_fonte_e_giu_resta_l_acqua_gia_salvata(fonte: SimpleNamespace) -> None:
    _aggiungi(fonte, EVENTO + timedelta(days=1))
    prima = await _acqua(fonte)
    fonte.giu = True
    assert await _acqua(fonte, gia_acqua=prima) == prima
    # Con l'ora corretta quell'immagine è di prima dell'evento: non vale più.
    dopo = await _acqua(
        fonte, gia_acqua=prima, evento=EVENTO + timedelta(days=2), adesso=EVENTO + timedelta(days=9)
    )
    assert dopo == foto.Acqua(status="failed")


async def test_l_acqua_da_sola_basta_a_tenere_la_serie(fonte: SimpleNamespace) -> None:
    _aggiungi(fonte, EVENTO + timedelta(days=1))
    vista = await _acqua(fonte)
    serie = await archivio.leggi(fonte.store, "20230517-040012-flood")
    assert serie is not None and serie.file_salvati() == [vista.file]
    await archivio.togli_superate(fonte.store, serie)
    assert await archivio.leggi_foto(fonte.store, serie.id, vista.file or "")
    assert foto.scegli_pubbliche([serie], {serie.id: 1}, CFG.pubblico) == [serie]


def test_una_serie_salvata_prima_dell_acqua_si_legge_ancora() -> None:
    vecchia = {
        "id": "20230517-040012-flood",
        "istat_code": "040012",
        "name": "Forlì",
        "aoi_id": "it-emilia-romagna",
        "hazard": "flood",
        "event_at": EVENTO,
        "created_at": EVENTO,
        "bounds": AREA.bounds,
        "attribution": "",
        "images": [],
    }
    assert foto.Serie.model_validate(vecchia).water is None
