"""Le foto Sentinel prima e dopo un evento: scelte, spesa, archivio, API, fotografia."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi import FastAPI
from rasterio.io import MemoryFile

from limen.api.dependencies import _get_deps
from limen.api.endpoints import satellite
from limen.cli import satellite_images as comando
from limen.core import satellite_images as foto
from limen.core.models.hazard import HazardType
from limen.data import satellite_images as archivio
from limen.data.object_store.filesystem import FilesystemObjectStore
from limen.integrations.copernicus import cdse_budget

EVENTO = datetime(2026, 12, 25, 11, tzinfo=UTC)
ADESSO = datetime(2026, 12, 27, 16, tzinfo=UTC)
CFG = foto.carica_config()
AREA = foto.riquadro(8.63, 45.87, CFG.area.lato_km)


def _scena(quando: datetime, *, tipo: str = "s2", orbita: int = 1, intera: bool = True) -> Any:
    o, s, e, n = AREA.bounds
    if not intera:
        e = o + (e - o) / 2
    return SimpleNamespace(
        id=f"{tipo}-{quando.isoformat()}-{orbita}",
        datatake_id=None,
        time=quando,
        platform="sentinel-2a" if tipo == "s2" else "sentinel-1c",
        relative_orbit=orbita,
        geometry={"type": "Polygon", "coordinates": [[[o, s], [e, s], [e, n], [o, n], [o, s]]]},
    )


def _giorno(corpo: dict[str, Any]) -> date:
    dal = corpo["input"]["data"][0]["dataFilter"]["timeRange"]["from"]
    return datetime.fromisoformat(dal).date()


def _tiff(bande: list[int], lato: int = 8) -> bytes:
    dati = np.stack([np.full((lato, lato), b, dtype="uint8") for b in bande])
    with MemoryFile() as m:
        with m.open(driver="GTiff", width=lato, height=lato, count=len(bande), dtype="uint8") as d:
            d.write(dati)
        return bytes(m.read())


def test_l_area_misura_venti_chilometri_sul_terreno() -> None:
    from pyproj import Geod

    o, s, e, _ = AREA.bounds
    _, _, metri = Geod(ellps="WGS84").inv(o, (s + AREA.bounds[3]) / 2, e, (s + AREA.bounds[3]) / 2)
    assert metri == pytest.approx(20_000, rel=0.005)


def test_un_passaggio_che_copre_mezza_area_non_si_usa() -> None:
    q = EVENTO - timedelta(days=1)
    assert foto.passaggi([_scena(q, intera=False)], AREA, 0.9) == []
    assert [p.satellite for p in foto.passaggi([_scena(q)], AREA, 0.9)] == ["Sentinel-2A"]


def test_il_radar_prima_e_dopo_viene_dalla_stessa_orbita() -> None:
    p = foto.passaggi(
        [
            _scena(EVENTO - timedelta(days=1), tipo="s1", orbita=7),
            _scena(EVENTO - timedelta(days=5), tipo="s1", orbita=9),
            _scena(EVENTO + timedelta(days=1), tipo="s1", orbita=9),
        ],
        AREA,
        0.9,
    )
    prima, dopo = foto.coppia_radar(p, EVENTO)
    assert prima is not None and dopo is not None
    assert prima.orbita == dopo.orbita == 9


def test_senza_una_coppia_il_radar_tiene_quello_che_c_e() -> None:
    p = foto.passaggi([_scena(EVENTO - timedelta(days=1), tipo="s1")], AREA, 0.9)
    prima, dopo = foto.coppia_radar(p, EVENTO)
    assert prima is not None and dopo is None


@pytest.mark.parametrize(
    ("momento", "adesso", "nuvolose", "atteso"),
    [
        ("after", ADESSO, True, "not_yet"),
        ("after", EVENTO + timedelta(days=13), True, "cloudy"),
        ("after", EVENTO + timedelta(days=13), False, "no_pass"),
        ("before", ADESSO, False, "no_pass"),
    ],
)
def test_ogni_assenza_ha_il_suo_motivo(
    momento: foto.Momento, adesso: datetime, nuvolose: bool, atteso: str
) -> None:
    assert foto.motivo_assenza(momento, EVENTO, adesso, CFG, nuvolose=nuvolose) == atteso


@pytest.mark.parametrize(
    ("istat", "hazard", "when"),
    [
        ("12", "wildfire", "2026-12-25T12:00+01:00"),
        ("012141", "valanga", "2026-12-25T12:00+01:00"),
        ("012141", "wildfire", "ieri"),
        ("012141", "wildfire", "2026-12-25T12:00"),
        ("012141", "wildfire", "2027-01-25T12:00+01:00"),
        ("012141", "wildfire", "2010-01-25T12:00+01:00"),
    ],
)
def test_una_richiesta_sbagliata_si_dice_prima_di_spendere(
    istat: str, hazard: str, when: str
) -> None:
    with pytest.raises(comando.RichiestaNonValidaError):
        comando.interpreta(istat, hazard, when, ADESSO)


def test_una_serie_costa_meno_di_un_decimo_del_tetto_mensile() -> None:
    assert foto.costo_massimo(AREA, CFG) < 100


@pytest.fixture()
def mondo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[SimpleNamespace]:
    """Catalogo, Copernicus e registro della spesa sostituiti; archivio vero su disco."""
    m = SimpleNamespace(
        store=FilesystemObjectStore(tmp_path / "obj"),
        s2=[_scena(EVENTO - timedelta(days=2)), _scena(EVENTO + timedelta(days=1))],
        s1=[_scena(EVENTO + timedelta(days=d), tipo="s1") for d in (-5, 1)],
        nubi=0,
        valida=1,
        rotte=False,
        rotta_se=lambda _c: False,
        richieste=[],
        diario=[],
        speso=0.0,
    )

    async def fetch_scenes(_c: Any, _g: Any, _dal: Any, _al: Any, *, collections: Any) -> Any:
        return m.s2 if "sentinel-2" in collections[0] else m.s1

    class Hub:
        def __init__(self, *_: Any, **__: Any) -> None: ...
        async def __aenter__(self) -> Hub:
            return self

        async def __aexit__(self, *_: Any) -> None: ...
        async def process(self, corpo: dict[str, Any], *, pu: float) -> bytes:
            m.diario.append("richiesta")
            m.richieste.append(corpo)
            if m.rotta_se(corpo):
                raise httpx.ReadTimeout("giù")
            if "SCL" in corpo["evalscript"]:
                return _tiff([m.nubi, m.valida])
            if m.rotte:
                raise httpx.ReadTimeout("giù")
            return _tiff([90, 255] if '"VV"' in corpo["evalscript"] else [10, 20, 30, 255])

    async def comune(istat: str) -> comando.Comune:
        return comando.Comune(istat, "Sangiano", "it-lombardia", 8.63, 45.87)

    async def somma(*_: Any) -> float:
        return float(m.speso)

    async def registra(**kw: Any) -> None:
        m.diario.append("prenotata")
        m.speso += kw["metadata"]["pu"]

    monkeypatch.setenv("CDSE_CLIENT_ID", "sh-prova")
    monkeypatch.setenv("CDSE_CLIENT_SECRET", "segreto")

    async def nessuna_acqua(*_a: Any) -> list[Any]:
        return []

    monkeypatch.setattr("copernicus_ems.scenes.fetch_scenes", fetch_scenes)
    monkeypatch.setattr("copernicus_ems.sentinelhub.SentinelHub", Hub)
    monkeypatch.setattr(comando, "_comune", comune)
    monkeypatch.setattr(comando.gfm, "cerca", nessuna_acqua)
    monkeypatch.setattr(cdse_budget, "speso", lambda _a: somma())
    monkeypatch.setattr(cdse_budget.dataset_versions_repo, "record", registra)
    yield m


async def _esegui(m: SimpleNamespace, adesso: datetime = ADESSO) -> dict[str, Any]:
    return await comando.esegui("012141", HazardType.WILDFIRE, EVENTO, m.store, adesso=adesso)


async def test_quattro_foto_salvate_con_data_e_attribuzione(mondo: SimpleNamespace) -> None:
    esito = await _esegui(mondo)
    assert esito["foto"] == 4 and esito["mancanti"] == {}
    assert esito["acqua"] == "not_yet"
    [serie] = await archivio.elenca(mondo.store)
    assert serie.id == "20261225-012141-wildfire"
    assert [(f.kind, f.moment) for f in serie.images] == list(foto.FOTO)
    assert serie.attribution == "Contains modified Copernicus Sentinel data 2026"
    assert [f.hours_from_event for f in serie.images] == [-48.0, 24.0, -120.0, 24.0]
    nome = serie.images[3].file
    assert nome == "radar_after_20261226T110000.webp"
    dati = await archivio.leggi_foto(mondo.store, serie.id, nome)
    with MemoryFile(dati) as m, m.open() as src:
        assert src.driver == "WEBP"


async def test_la_spesa_si_prenota_prima_di_ogni_richiesta(mondo: SimpleNamespace) -> None:
    await _esegui(mondo)
    assert mondo.diario == ["prenotata", "richiesta"] * 6


async def test_oltre_il_tetto_non_parte_nessuna_richiesta(mondo: SimpleNamespace) -> None:
    mondo.speso = 990.0
    with pytest.raises(cdse_budget.OltreTettoError):
        await _esegui(mondo)
    assert mondo.richieste == []


async def test_rilanciare_non_richiede_le_foto_gia_salvate(mondo: SimpleNamespace) -> None:
    await _esegui(mondo)
    mondo.richieste.clear()
    assert (await _esegui(mondo))["foto"] == 4
    assert mondo.richieste == []


async def test_le_nubi_sull_area_scartano_la_foto_ottica(mondo: SimpleNamespace) -> None:
    mondo.nubi = 1
    esito = await _esegui(mondo, EVENTO + timedelta(days=20))
    assert esito["mancanti"] == {"optical_before": "cloudy", "optical_after": "cloudy"}


async def test_un_immagine_vuota_non_e_una_nube(mondo: SimpleNamespace) -> None:
    mondo.valida = 0
    esito = await _esegui(mondo, EVENTO + timedelta(days=20))
    assert esito["mancanti"] == {"optical_before": "no_pass", "optical_after": "no_pass"}


def test_la_finestra_prende_il_passaggio_e_non_l_orbita_dopo() -> None:
    p = foto.Passaggio("Sentinel-2A", EVENTO, 1)
    finestra = foto.richiesta_nubi(AREA, p, CFG).corpo["input"]["data"][0]["dataFilter"][
        "timeRange"
    ]
    dal, al = (datetime.fromisoformat(finestra[k]) for k in ("from", "to"))
    assert timedelta(minutes=30) <= al - EVENTO < timedelta(minutes=95)
    assert dal == EVENTO - (al - EVENTO)


async def test_uno_scarico_fallito_si_dice(mondo: SimpleNamespace) -> None:
    mondo.rotte = True
    esito = await _esegui(mondo)
    assert set(esito["mancanti"].values()) == {"failed"} and esito["foto"] == 0


async def test_una_foto_gia_salvata_resta_se_quella_nuova_fallisce(
    mondo: SimpleNamespace,
) -> None:
    await _esegui(mondo)
    mondo.s2 = [_scena(EVENTO - timedelta(days=1)), mondo.s2[1]]
    mondo.rotte = True
    esito = await _esegui(mondo)
    assert esito["foto"] == 4
    [serie] = await archivio.elenca(mondo.store)
    assert serie.images[0].hours_from_event == -48.0


async def test_si_conservano_solo_le_serie_piu_recenti(mondo: SimpleNamespace) -> None:
    await _esegui(mondo)
    [prima] = await archivio.elenca(mondo.store)
    nuova = prima.model_copy(
        update={"id": "20261226-012141-wildfire", "created_at": ADESSO + timedelta(days=1)}
    )
    await archivio.salva(mondo.store, nuova)
    assert await archivio.sfoltisci(mondo.store, 1) == [prima.id]
    assert [s.id for s in await archivio.elenca(mondo.store)] == [nuova.id]
    assert await mondo.store.list(f"{archivio.RADICE}/{prima.id}/") == []


def _client(store: object) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(satellite.router)
    app.dependency_overrides[_get_deps] = lambda: SimpleNamespace(object_store=store)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_l_api_elenca_e_serve_le_foto(mondo: SimpleNamespace) -> None:
    await _esegui(mondo)
    async with _client(mondo.store) as c:
        corpo = (await c.get("/api/satellite/images")).json()
        assert corpo["available"] is True
        base = f"/api/satellite/images/{corpo['sets'][0]['id']}"
        nome = corpo["sets"][0]["images"][0]["file"]
        assert (await c.get(f"{base}/{nome}")).headers["content-type"] == "image/webp"
        assert (await c.get(f"{base}/manifest.json")).status_code == 404
        assert (await c.get(f"{base}/..%2f..%2fsegreto")).status_code == 404


async def test_un_archivio_illeggibile_non_e_nessuna_foto() -> None:
    class Giu:
        async def list(self, _prefisso: str) -> list[str]:
            raise RuntimeError("S3 non risponde")

    async with _client(Giu()) as c:
        assert (await c.get("/api/satellite/images")).json() == {"available": False, "sets": []}


async def test_una_scheda_rovinata_non_nasconde_le_altre(mondo: SimpleNamespace) -> None:
    await _esegui(mondo)
    await mondo.store.put(f"{archivio.RADICE}/20250101-012141-flood/manifest.json", b"{")
    assert [s.id for s in await archivio.elenca(mondo.store)] == ["20261225-012141-wildfire"]


async def test_una_sonda_che_non_risponde_non_perde_le_foto_gia_pagate(
    mondo: SimpleNamespace,
) -> None:
    mondo.rotta_se = lambda c: "SCL" in c["evalscript"] and _giorno(c) > EVENTO.date()
    esito = await _esegui(mondo)
    assert esito["mancanti"] == {"optical_after": "failed"}
    # Due tentativi per la sonda rotta, tutti e due contati.
    assert mondo.diario.count("prenotata") == mondo.diario.count("richiesta") == 6


async def test_il_tetto_finito_a_meta_tiene_cio_che_e_stato_scaricato(
    mondo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    vero = cdse_budget.prenota

    async def finito(pu: float, cosa: str, adesso: datetime) -> None:
        if "radar" in cosa:
            raise cdse_budget.OltreTettoError("finito")
        await vero(pu, cosa, adesso)

    monkeypatch.setattr(cdse_budget, "prenota", finito)
    esito = await _esegui(mondo)
    assert esito["foto"] == 2
    assert len(await archivio.elenca(mondo.store)) == 1


async def test_se_le_foto_non_possono_partire_l_acqua_resta(
    mondo: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def finito(*_a: Any) -> None:
        raise cdse_budget.OltreTettoError("finito")

    monkeypatch.setattr(cdse_budget, "controlla", finito)
    with pytest.raises(cdse_budget.OltreTettoError):
        await _esegui(mondo)
    [serie] = await archivio.elenca(mondo.store)
    assert serie.water is not None and serie.water.status == "not_yet"


async def test_la_coppia_radar_non_mescola_le_orbite(mondo: SimpleNamespace) -> None:
    mondo.s1 = [_scena(EVENTO - timedelta(days=1), tipo="s1", orbita=7)]
    await _esegui(mondo)
    mondo.s1 += [
        _scena(EVENTO - timedelta(days=5), tipo="s1", orbita=9),
        _scena(EVENTO + timedelta(days=1), tipo="s1", orbita=9),
    ]
    mondo.rotta_se = lambda c: '"VV"' in c["evalscript"] and _giorno(c) < EVENTO.date()
    esito = await _esegui(mondo)
    assert esito["mancanti"] == {"radar_before": "failed"}


async def test_corretta_l_ora_una_foto_di_prima_non_resta_dopo(mondo: SimpleNamespace) -> None:
    mondo.s2 = [_scena(EVENTO + timedelta(hours=1))]
    await _esegui(mondo)
    mondo.rotte = True
    tardi = EVENTO + timedelta(hours=3)
    await comando.esegui("012141", HazardType.WILDFIRE, tardi, mondo.store, adesso=ADESSO)
    [serie] = await archivio.elenca(mondo.store)
    assert serie.images[1].file is None
    assert serie.images[3].hours_from_event == 21.0


def test_un_radar_quasi_vuoto_non_e_una_foto() -> None:
    dati = np.zeros((2, 10, 10), dtype="uint8")
    dati[1, 0, 0] = 255
    with MemoryFile() as m:
        with m.open(driver="GTiff", width=10, height=10, count=2, dtype="uint8") as d:
            d.write(dati)
        tiff = bytes(m.read())
    with pytest.raises(ValueError, match="non copre"):
        comando._in_webp(tiff, 75, 0.9)


async def test_nel_sito_pubblico_entrano_le_piu_recenti_entro_il_peso(
    mondo: SimpleNamespace,
) -> None:
    await _esegui(mondo)
    [s] = await archivio.elenca(mondo.store)
    serie = [
        s.model_copy(update={"id": f"n{i}", "event_at": EVENTO - timedelta(days=i)})
        for i in range(4)
    ]
    pesi = {f"n{i}": 15_000_000 for i in range(4)}
    limite = foto.Pubblico(serie=10, peso_mb=40)
    assert [x.id for x in foto.scegli_pubbliche(serie, pesi, limite)] == ["n0", "n1"]
