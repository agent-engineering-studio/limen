"""Copertura di Copernicus GFM sui casi EMS (#1071): coppie, maschere, esiti. Senza rete."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from limen.cli import gfm_coverage
from limen.core import copertura_gfm as gfm

_T = datetime(2025, 3, 17, 5, 28, tzinfo=UTC)
_QUADRATO = "POLYGON((11 44, 11.1 44, 11.1 44.1, 11 44.1, 11 44))"


def _scena(ore: float = 0.0, *, orbita: int = 1000, est: float = 12.0, **item: Any) -> gfm.Scena:
    inizio = _T + timedelta(hours=ore)
    base = {
        "id": f"item-{orbita}",
        "elaborato": inizio + timedelta(hours=2),
        "pubblicato": inizio + timedelta(hours=3),
        "versione": "v",
        "estensione": True,
        "esclusione": True,
        "acqua": True,
    }
    return gfm.Scena(
        satellite="S1A",
        orbita=orbita,
        inizio=inizio,
        impronta=[(10, 43), (est, 43), (est, 45), (10, 45), (10, 43)],
        item=[gfm.Item(**(base | item))],
    )


def _prodotto(
    scene: list[gfm.Scena],
    *,
    sensori: tuple[str, ...] = ("Pleiades",),
    disegnato: bool = True,
    fenomeni: tuple[str, ...] = ("Flooded area",),
    osservabili: int | None = 80,
) -> gfm.Prodotto:
    misura = None
    if scene and osservabili is not None:
        misura = gfm.Misura(
            orbita=scene[-1].orbita,
            pixel=100,
            visti=100,
            osservabili=osservabili,
            permanente=0,
            allagati=1,
            finestre=[],
        )
    return gfm.Prodotto(
        area=1,
        nome="A",
        tipo="GRA",
        numero=0,
        immagini=[gfm.Immagine(sensore=s, acquisita=_T) for s in sensori],
        consegnato=None,
        perimetro=_QUADRATO,
        disegnato=disegnato,
        fenomeni=list(fenomeni),
        misura=misura,
    )


def _riga(scene: list[gfm.Scena], **altro: Any) -> gfm.Riga:
    prodotto = _prodotto(scene, **altro)
    evento = gfm.Evento(codice="E", luogo="qui", prodotti=[prodotto], scene=scene)
    return gfm.valuta(evento, prodotto)


def test_una_coppia_indipendente_e_vicina_si_usa() -> None:
    riga = _riga([_scena(-5)])
    assert (riga.referenza, riga.esclusa, riga.osservabile) == ("indipendente", None, 0.8)
    assert gfm.esito_evento([riga])[0] == "GO"


def test_la_stessa_scena_non_e_una_prova_indipendente() -> None:
    riga = _riga([_scena(-0.01)], sensori=("Sentinel-1",))
    assert riga.referenza == "stessa scena"
    assert riga.esclusa is not None
    assert gfm.esito_evento([riga])[0] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    ("riga", "motivo"),
    [
        (lambda: _riga([_scena(30)]), "30 ore"),
        (lambda: _riga([_scena(1, est=11.05)]), "ripresa solo al 50%"),
        (lambda: _riga([_scena(1, esclusione=False)]), "manca una maschera"),
        (lambda: _riga([_scena(1)], osservabili=None), "non misurata"),
        (lambda: _riga([_scena(1)], osservabili=49), "osservabile solo al 49%"),
        (lambda: _riga([]), "nessun passaggio"),
        (lambda: _riga([_scena(1)], sensori=()), "nessuna immagine"),
        (lambda: _riga([_scena(1)], sensori=("SPOT-6-7", "aerial")), "non l'ora"),
        (lambda: _riga([_scena(1)], fenomeni=("Landslide",)), "non un allagamento"),
        (lambda: _riga([_scena(1)], disegnato=False), "non ha disegnato"),
    ],
)
def test_ogni_esclusione_dice_il_suo_motivo(riga: Any, motivo: str) -> None:
    assert motivo in (riga().esclusa or "")


def test_un_passaggio_pieno_batte_uno_piu_vicino_ma_parziale() -> None:
    riga = _riga([_scena(1, orbita=1, est=11.05), _scena(10, orbita=2)])
    assert riga.passaggio is not None and riga.passaggio.orbita == 2


def test_un_nodata_non_e_asciutto_e_l_acqua_di_norma_sta_a_parte() -> None:
    dentro = np.array([[True, True, True, True, True, False]])
    piena = np.array([[1, 0, 255, 1, 0, 1]], dtype=np.uint8)
    esclusione = np.array([[0, 0, 0, 1, 0, 0]], dtype=np.uint8)
    acqua = np.array([[0, 0, 0, 0, 1, 0]], dtype=np.uint8)
    # Cinque pixel: allagato, asciutto, senza dato, escluso, acqua di norma.
    assert gfm.conta([(piena, esclusione, acqua)], dentro) == (5, 4, 2, 1, 1)
    # Una seconda scena vede ciò che la prima non vedeva.
    seconda = np.array([[255, 255, 1, 255, 255, 255]], dtype=np.uint8)
    pulita = np.zeros((1, 6), dtype=np.uint8)
    due = [(piena, esclusione, acqua), (seconda, pulita, acqua)]
    assert gfm.conta(due, dentro) == (5, 5, 3, 1, 2)


def test_tutto_nodata_non_e_osservabile() -> None:
    vuoto = np.full((2, 2), 255, dtype=np.uint8)
    zeri = np.zeros((2, 2), dtype=np.uint8)
    dentro = np.ones((2, 2), dtype=bool)
    assert gfm.conta([(vuoto, zeri, zeri)], dentro) == (4, 0, 0, 0, 0)


def test_un_riprocessamento_non_e_un_ritardo() -> None:
    (fresco,) = gfm.passaggi(_prodotto([]), [_scena(1)])
    assert fresco.ritardo == timedelta(hours=3)
    vecchia = _scena(1, pubblicato=_T + timedelta(days=400))
    (rifatto,) = gfm.passaggi(_prodotto([]), [vecchia])
    assert rifatto.ritardo is None


def test_l_esito_complessivo_vuole_tutti_d_accordo() -> None:
    assert gfm.esito(["GO", "GO"]) == "GO"
    assert gfm.esito(["GO", "GO", "NO-GO"]) == "INCONCLUSIVE"
    assert gfm.esito(["NO-GO"]) == "NO-GO"
    assert gfm.esito([]) == "INCONCLUSIVE"


def test_lo_snapshot_vero() -> None:
    s = gfm.carica()
    righe = gfm.confronta(s)
    esiti = {
        e.codice: gfm.esito_evento([r for r in righe if r.evento == e.codice])[0] for e in s.eventi
    }
    assert esiti == {"EMSR664": "GO", "EMSR795": "GO", "EMSR843": "NO-GO"}
    motivi = {(r.evento, r.prodotto.nome, r.prodotto.tipo): r.esclusa for r in righe}
    assert len(righe) == 24
    assert sorted(r.prodotto.nome for r in righe if r.esclusa is None) == [
        "Budrio",
        "Forlì",
        "Forlì",
        "Ravenna",
        "Sesto Fiorentino",
    ]
    assert "foto aerea" in (motivi["EMSR664", "Lugo", "GRA"] or "")
    assert "frane" in (motivi["EMSR843", "Blevio", "GRA"] or "")
    assert {r.prodotto.nome for r in righe if r.referenza == "stessa scena"} == {
        "Sesto Fiorentino",
        "Montelupo",
    }
    # Il prodotto di dettaglio su Forlì copre 50 km², non i 3200 dell'area.
    forli = next(r for r in righe if r.prodotto.nome == "Forlì" and r.prodotto.tipo == "GRA")
    assert gfm.area_km2(forli.prodotto) == pytest.approx(50.4, abs=0.5)


async def test_il_rapporto_si_scrive_senza_raster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gfm_coverage, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(gfm_coverage, "SAMPLE_DIR", "")
    assert await gfm_coverage.run() == 0
    testo = (tmp_path / "gfm_ems.md").read_text(encoding="utf-8")
    assert "i raster non c'erano" in testo
    assert "Contains modified Copernicus Emergency Management Service information" in testo


def test_i_pixel_si_rifanno_dai_raster(tmp_path: Path) -> None:
    import rasterio
    from rasterio.transform import from_origin

    trasformata = from_origin(10.9, 44.2, 0.01, 0.01)
    raster = {}
    for nome, valore in (("piena", 1), ("esclusione", 0), ("acqua", 0)):
        dati = np.full((30, 30), valore, dtype=np.uint8)
        with rasterio.open(
            tmp_path / f"{nome}.tif",
            "w",
            driver="GTiff",
            width=30,
            height=30,
            count=1,
            dtype="uint8",
            crs="EPSG:4326",
            transform=trasformata,
        ) as d:
            d.write(dati, 1)
        impronta = hashlib.sha256((tmp_path / f"{nome}.tif").read_bytes()).hexdigest()
        raster[nome] = gfm.Raster(file=f"{nome}.tif", sha256=impronta)
    finestra = gfm.FinestraItem(item="i", **raster)
    prodotto = _prodotto([])
    assert gfm_coverage.riconta(prodotto, [finestra], tmp_path) == (100, 100, 100, 0, 100)
    (tmp_path / "esclusione.tif").write_bytes(b"altro")
    with pytest.raises(RuntimeError, match="non è quello dello snapshot"):
        gfm_coverage.riconta(prodotto, [finestra], tmp_path)
