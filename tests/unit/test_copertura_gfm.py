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


def _riga(
    scene: list[gfm.Scena],
    *,
    sensore: str | None = "Pleiades",
    osservato: bool = True,
    osservabili: int | None = 80,
) -> gfm.Riga:
    misure = [
        gfm.Misura(
            orbita=s.orbita, pixel=100, visti=100, osservabili=osservabili, piena=1, finestre=[]
        )
        for s in scene
        if osservabili is not None
    ]
    prodotto = gfm.Prodotto(
        tipo="GRA",
        numero=0,
        sensore=sensore,
        acquisito=_T if sensore else None,
        consegnato=None,
        evento_osservato=osservato,
    )
    area = gfm.Area(numero=1, nome="A", perimetro=_QUADRATO, prodotti=[prodotto], misure=misure)
    evento = gfm.Evento(codice="E", luogo="qui", aree=[area], scene=scene)
    snapshot = gfm.Snapshot(
        formato=1,
        versione=1,
        raccolto="oggi",
        fonti=[],
        condizioni="",
        attribuzione="",
        eventi=[evento],
    )
    (riga,) = gfm.confronta(snapshot)
    return riga


def test_una_coppia_indipendente_e_vicina_si_usa() -> None:
    riga = _riga([_scena(-5)])
    assert (riga.referenza, riga.esclusa, riga.osservabile) == ("indipendente", None, 0.8)
    assert gfm.esito_evento([riga])[0] == "GO"


def test_la_stessa_scena_non_e_una_prova_indipendente() -> None:
    riga = _riga([_scena(-0.01)], sensore="Sentinel-1")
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
        (lambda: _riga([_scena(1)], sensore=None), "senza sensore"),
        (lambda: _riga([_scena(1)], sensore="aerial"), "senza l'ora"),
        (lambda: _riga([_scena(1)], osservato=False), "non ha disegnato"),
    ],
)
def test_ogni_esclusione_dice_il_suo_motivo(riga: Any, motivo: str) -> None:
    assert motivo in (riga().esclusa or "")


def test_un_passaggio_pieno_batte_uno_piu_vicino_ma_parziale() -> None:
    riga = _riga([_scena(1, orbita=1, est=11.05), _scena(10, orbita=2)])
    assert riga.passaggio is not None and riga.passaggio.orbita == 2


def test_un_nodata_non_e_asciutto() -> None:
    dentro = np.array([[True, True, True, True, False]])
    estensione = np.array([[1, 0, 255, 1, 1]], dtype=np.uint8)
    esclusione = np.array([[0, 0, 0, 1, 0]], dtype=np.uint8)
    assert gfm.conta([(estensione, esclusione)], dentro) == (4, 3, 2, 1)
    # Una seconda scena vede ciò che la prima non vedeva.
    seconda = np.array([[255, 255, 1, 255, 255]], dtype=np.uint8)
    pulita = np.zeros((1, 5), dtype=np.uint8)
    assert gfm.conta([(estensione, esclusione), (seconda, pulita)], dentro) == (4, 4, 3, 2)


def test_tutto_nodata_non_e_osservabile() -> None:
    vuoto = np.full((2, 2), 255, dtype=np.uint8)
    dentro = np.ones((2, 2), dtype=bool)
    assert gfm.conta([(vuoto, np.zeros((2, 2), dtype=np.uint8))], dentro) == (4, 0, 0, 0)


def test_un_riprocessamento_non_e_un_ritardo() -> None:
    (fresco,) = gfm.passaggi(_riga([_scena(1)]).area, [_scena(1)])
    assert fresco.ritardo == timedelta(hours=3)
    vecchia = _scena(1, pubblicato=_T + timedelta(days=400))
    (rifatto,) = gfm.passaggi(_riga([vecchia]).area, [vecchia])
    assert rifatto.ritardo is None


def test_esito_complessivo() -> None:
    assert gfm.esito(["GO", "GO", "NO-GO"]) == "GO"
    assert gfm.esito(["GO", "NO-GO"]) == "INCONCLUSIVE"
    assert gfm.esito(["NO-GO"]) == "NO-GO"
    assert gfm.esito([]) == "INCONCLUSIVE"


def test_lo_snapshot_vero() -> None:
    s = gfm.carica()
    righe = gfm.confronta(s)
    esiti = {
        e.codice: gfm.esito_evento([r for r in righe if r.evento == e.codice])[0] for e in s.eventi
    }
    assert esiti == {"EMSR664": "GO", "EMSR795": "GO", "EMSR843": "NO-GO"}
    assert len(righe) == 24
    assert sum(1 for r in righe if r.esclusa is None) == 6
    assert {r.area.nome for r in righe if r.referenza == "stessa scena"} == {
        "Sesto Fiorentino",
        "Montelupo",
    }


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
    finestre = []
    for nome, valore in (("x_ensemble_flood_extent.tif", 1), ("x_exclusion_mask.tif", 0)):
        dati = np.full((30, 30), valore, dtype=np.uint8)
        with rasterio.open(
            tmp_path / nome,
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
        impronta = hashlib.sha256((tmp_path / nome).read_bytes()).hexdigest()
        finestre.append(gfm.FinestraRaster(file=nome, sha256=impronta))
    area = _riga([_scena(1)]).area
    misura = gfm.Misura(
        orbita=1000, pixel=100, visti=100, osservabili=100, piena=100, finestre=finestre
    )
    assert gfm_coverage.riconta(area, misura, tmp_path) == (100, 100, 100, 100)
    (tmp_path / "x_exclusion_mask.tif").write_bytes(b"altro")
    with pytest.raises(RuntimeError, match="non è quello dello snapshot"):
        gfm_coverage.riconta(area, misura, tmp_path)
