"""``esempi`` nel manifest della demo: la cella vera accanto a ogni algoritmo."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import pytest

from limen.demo import esporta as modulo
from limen.demo.contratto import Contratto
from tests.demo_di_prova import TILE_FINTA, indicizza, verifica_demo

QUANDO = datetime(2026, 12, 24, 7, 0, tzinfo=UTC)

#: cella -> (lon, lat) del centroide, come li dà la lettura delle celle.
CENTROIDI = {
    "it-puglia|1|1": (16.123449, 41.123451),
    "it-puglia|2|2": (16.5, 41.5),
    "it-puglia|3|3": (17.0, 40.0),
}


def _contratto() -> Contratto:
    voce = {
        "richieste": ["/api/cell/{cella}/breakdown?hazard={hazard}"],
        "parametri": {"hazard": ["landslide", "flood", "wildfire"]},
        "ammessi": ["score", "level", "measured"],
        "ridotta": True,
        "facoltativa": True,
    }
    return Contratto.model_validate(
        {
            "tetto_mb": 1,
            "zoom_celle": [7, 10],
            "vietati": [],
            "nazionali": [],
            "per_aoi": [],
            "per_comune": [],
            "per_cella": [voce],
            "lab": [],
            "fuori": {},
        }
    )


class _Conn:
    async def fetch(self, query: str, *_args: Any) -> Sequence[dict[str, Any]]:
        if query == modulo._PERICOLI:
            return [{"hazard": "landslide"}]
        if query == modulo._AGGIORNAMENTI:
            return [
                {"aoi_id": "it-puglia", "quale": "adesso", "hazard": "landslide", "quando": QUANDO},
                {"aoi_id": "it-puglia", "quale": "comuni", "hazard": "landslide", "quando": QUANDO},
            ]
        if query == modulo._CELLE:
            return [
                {
                    "aoi_id": "it-puglia",
                    "cell_id": c,
                    "completa": True,
                    "non_misurata": False,
                    "lon": lon,
                    "lat": lat,
                }
                for c, (lon, lat) in CENTROIDI.items()
            ]
        return []

    async def fetchval(self, _query: str) -> bool:
        return False


@asynccontextmanager
async def _acquire() -> AsyncIterator[_Conn]:
    yield _Conn()


async def _manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    schede: dict[tuple[str, str], tuple[float, bool]],
) -> dict[str, Any]:
    """Esporta con le sole schede date: (cella, pericolo) -> (punteggio, misurata)."""

    def rispondi(richiesta: httpx.Request) -> httpx.Response:
        cella = unquote(richiesta.url.path).split("/")[3]
        scheda = schede.get((cella, richiesta.url.params["hazard"]))
        if scheda is None:
            return httpx.Response(404)
        punteggio, misurata = scheda
        corpo = {"score": punteggio, "level": "Low", "measured": misurata}
        return httpx.Response(200, json=corpo)

    monkeypatch.setattr(modulo, "acquire", _acquire)
    monkeypatch.setattr(modulo, "carica_contratto", _contratto)
    monkeypatch.setattr(modulo, "_attribuzioni", lambda _anno: ["prova"])
    transport = httpx.MockTransport(rispondi)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await modulo.esporta(tmp_path, aoi=["it-puglia"], client=client, lab=client, tile=None)
    return dict(json.loads((tmp_path / "data" / "manifest.json").read_text()))


async def test_la_cella_col_punteggio_piu_alto_per_pericolo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = await _manifest(
        tmp_path,
        monkeypatch,
        {
            ("it-puglia|1|1", "landslide"): (0.207, True),
            ("it-puglia|2|2", "landslide"): (0.1, True),
            ("it-puglia|2|2", "flood"): (0.4, True),
        },
    )
    assert manifest["esempi"]["landslide"] == {
        "cell_id": "it-puglia|1|1",
        "lon": 16.1234,
        "lat": 41.1235,
        "score": 0.207,
        "level": "Low",
    }
    assert manifest["esempi"]["flood"]["cell_id"] == "it-puglia|2|2"


async def test_a_parita_vince_il_cell_id_minore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = await _manifest(
        tmp_path,
        monkeypatch,
        {(c, "landslide"): (0.3, True) for c in reversed(CENTROIDI)},
    )
    assert manifest["esempi"]["landslide"]["cell_id"] == "it-puglia|1|1"


async def test_una_non_misurata_non_e_mai_un_esempio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = await _manifest(
        tmp_path,
        monkeypatch,
        {
            ("it-puglia|1|1", "landslide"): (0.9, False),
            ("it-puglia|2|2", "landslide"): (0.1, True),
            ("it-puglia|3|3", "flood"): (0.8, False),
        },
    )
    assert manifest["esempi"]["landslide"]["cell_id"] == "it-puglia|2|2"
    # Nessuna cella misurata: la chiave manca, né null né zero.
    assert set(manifest["esempi"]) == {"landslide"}


async def test_il_manifest_con_gli_esempi_resta_formato_1_e_pubblicabile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = await _manifest(tmp_path, monkeypatch, {})
    assert manifest["esempi"] == {}
    assert manifest["formato"] == 1
    assert manifest.keys() >= verifica_demo._CHIAVI_MANIFEST
    assert manifest.keys() - verifica_demo._CHIAVI_MANIFEST == {"esempi"}
    dati = tmp_path / "data"
    (dati / "tiles").mkdir()
    for nome in verifica_demo.VISTE:
        (dati / "tiles" / f"{nome}.pmtiles").write_bytes(TILE_FINTA)
    indicizza(dati, manifest)
    archivio = tmp_path / "demo-data.tar.gz"
    verifica_demo.crea_archivio(dati, archivio)
    verifica_demo.verifica(archivio, tmp_path / "estratto", tetto_mb=1, adesso=datetime.now(UTC))


async def test_un_punteggio_zero_non_e_un_esempio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = await _manifest(tmp_path, monkeypatch, {("it-puglia|1|1", "flood"): (0.0, True)})
    assert "flood" not in manifest["esempi"]
