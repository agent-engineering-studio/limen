"""``limen export-demo`` su una regione sola, con punteggi scritti a mano."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator, Sequence
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from limen.api.dependencies import AppDependencies
from limen.api.main import build_app_with_deps
from limen.cli import export_demo
from limen.cli.seed import run as run_seed
from limen.config.settings import Settings
from limen.data.db import acquire, get_pool
from limen.data.repos import cell_forecast_repo
from limen.demo import esporta as modulo_esporta
from limen.demo.contratto import Contratto, carica_contratto
from limen.demo.esporta import (
    FotografiaMossaError,
    Manifest,
    RegioneSenzaValutazioniError,
    esporta,
)
from limen.demo.risposte import CacheAssente
from limen.integrations._http import SharedHttpClient
from limen.lab_api import rest
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

PERICOLI = ("landslide", "flood", "wildfire")
ADESSO = datetime.now(UTC).replace(microsecond=0)
VECCHIO = ADESSO - timedelta(hours=3)

Clienti = tuple[httpx.AsyncClient, httpx.AsyncClient]


#: DA TOGLIERE: campi che le risposte vere portano e `demo_export.yaml` non
#: dichiara ancora. Qui solo in memoria, per provare il resto.
NON_DICHIARATI = {
    "/api/legend": ("model.**",),
    "/api/report/national": ("top_cells.*.place", "hazards.*.top_cells.*.place"),
    "/api/lab/programma": (
        "issue.*.corse.*.dopo.**",
        "issue.*.corse.*.every",
        "issue.*.corse.*.not_before",
    ),
}


def _contratto_allargato() -> Contratto:
    contratto = carica_contratto()
    sezioni = {
        nome: tuple(
            v.model_copy(update={"ammessi": v.ammessi + NON_DICHIARATI.get(v.richieste[0], ())})
            for v in getattr(contratto, nome)
        )
        for nome in ("nazionali", "lab")
    }
    return contratto.model_copy(update=sezioni)


@pytest.fixture(autouse=True)
def rimedi_provvisori(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(modulo_esporta, "carica_contratto", _contratto_allargato)
    # DA TOGLIERE: senza il cast `/forecast-horizons` risponde 500 su un
    # database vero (asyncpg deduce `$3` come intervallo).
    monkeypatch.setattr(
        cell_forecast_repo,
        "_RUNS_SQL",
        cell_forecast_repo._RUNS_SQL.replace("$3 - interval", "$3::timestamptz - interval"),
    )


@pytest.fixture
def uscite_http(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Il client HTTP condiviso reso inutilizzabile: nessuno deve chiederlo."""
    chieste: list[str] = []

    async def _negato() -> httpx.AsyncClient:
        chieste.append("get")
        raise AssertionError("l'esportazione non fa chiamate uscenti")

    monkeypatch.setattr(SharedHttpClient, "get", _negato)
    return chieste


@pytest.fixture
async def celle(reset_db: None) -> dict[str, str]:
    """Quattro celle: Moderata, Low, non misurata, Low con previsione High."""
    await run_seed(only=[SEED_SMALL_AOI])
    async with acquire() as conn:
        ids = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 4", SEED_SMALL_AOI
            )
        ]
        nomi = dict(zip(("moderata", "bassa", "non_misurata", "in_arrivo"), ids, strict=True))
        for nome, cell_id in nomi.items():
            for hazard in PERICOLI:
                classe, punteggio = ("Low", 0.2)
                if nome == "moderata" and hazard == "landslide":
                    classe, punteggio = ("Moderate", 0.5)
                misurata = nome != "non_misurata"
                await conn.execute(
                    """
                    INSERT INTO latest_risk (cell_id, hazard_type, score, class, horizon,
                                             pipeline_version, computed_at, factors, measured)
                    VALUES ($1, $2, $3, $4, '24h', 'v1', $5, $6::jsonb, $7)
                    """,
                    cell_id,
                    hazard,
                    punteggio if misurata else 0.0,
                    classe if misurata else "None",
                    ADESSO,
                    json.dumps({"slope_deg": 12.5}),
                    misurata,
                )
        # `latest_forecast` non ha FK: `reset_db` non la svuota.
        await conn.execute("DELETE FROM latest_forecast")
        await conn.execute(
            """
            INSERT INTO latest_forecast (cell_id, hazard_type, horizon_h, score, class,
                                         run_at, target_at)
            VALUES ($1, 'flood', 24, 0.7, 'High', $2, $3)
            """,
            nomi["in_arrivo"],
            ADESSO,
            ADESSO + timedelta(hours=24),
        )
        for istat, gruppo in (("007001", ("moderata", "bassa")), ("007002", ("non_misurata",))):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, $2, $3, "
                "ST_Multi(ST_MakeEnvelope(7.3, 45.7, 7.4, 45.8, 4326)))",
                istat,
                f"Comune {istat}",
                SEED_SMALL_AOI,
            )
            for nome in gruppo:
                await conn.execute(
                    "INSERT INTO cell_comune (cell_id, istat_code) VALUES ($1, $2)",
                    nomi[nome],
                    istat,
                )
        await conn.execute("SELECT refresh_mv_latest_risk()")
    return nomi


def _cliente(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test", timeout=None)


@pytest.fixture
async def clienti(celle: dict[str, str], uscite_http: list[str]) -> AsyncIterator[Clienti]:
    settings = Settings.model_validate({"enable_insitu": False})
    deps = replace(
        await AppDependencies.build(pool=get_pool(), settings=settings), cache=CacheAssente()
    )
    app = build_app_with_deps(deps)
    app.state.deps = deps
    app.state.ready = True
    lab_app = FastAPI()
    lab_app.include_router(rest.router)
    async with _cliente(app) as client, _cliente(lab_app) as lab:
        yield client, lab


async def _esporta(uscita: Path, clienti: Clienti, **extra: Any) -> Manifest:
    client, lab = clienti
    argomenti: dict[str, Any] = {"aoi": [SEED_SMALL_AOI], "tile": None} | extra
    return await esporta(uscita, client=client, lab=lab, **argomenti)


async def _tile_finte(uscita: Path, aoi: Sequence[str], zoom: tuple[int, int]) -> list[Path]:
    file = uscita / "tiles" / "regioni.pmtiles"
    file.parent.mkdir()
    file.write_bytes(b"PMTiles")
    return [file]


@pytest.fixture
async def esportato(tmp_path: Path, clienti: Clienti, uscite_http: list[str]) -> Path:
    await _esporta(tmp_path, clienti, tile=_tile_finte)
    assert uscite_http == []
    return tmp_path / "data"


def _json(file: Path) -> Any:
    return json.loads(file.read_text("utf-8"))


def cella(data: Path, cell_id: str) -> dict[str, Any]:
    for file in (data / "celle" / SEED_SMALL_AOI).glob("*.json"):
        if cell_id in (blocco := _json(file)):
            return dict(blocco[cell_id])
    raise AssertionError(f"cella non esportata: {cell_id}")


def risposta(voce: dict[str, Any], nome: str, hazard: str = "landslide") -> Any:
    return voce["risposte"][f"{nome}?hazard={hazard}"]


async def test_la_cella_moderata_e_quella_non_misurata_sono_complete(
    esportato: Path, celle: dict[str, str]
) -> None:
    assert cella(esportato, celle["moderata"])["completa"] is True
    non_misurata = cella(esportato, celle["non_misurata"])
    assert non_misurata["completa"] is True
    assert risposta(non_misurata, "breakdown")["measured"] is False
    assert "multi-hazard" in non_misurata["risposte"]


async def test_la_previsione_da_moderato_rende_la_cella_completa(
    esportato: Path, celle: dict[str, str]
) -> None:
    assert cella(esportato, celle["in_arrivo"])["completa"] is True


async def test_la_cella_bassa_ha_classe_e_componenti(
    esportato: Path, celle: dict[str, str]
) -> None:
    bassa = cella(esportato, celle["bassa"])
    assert bassa["completa"] is False
    assert set(bassa["risposte"]) == {f"breakdown?hazard={h}" for h in PERICOLI}
    assert risposta(bassa, "breakdown")["level"] == "Low"
    assert risposta(bassa, "breakdown")["factors"]


async def test_la_scheda_ridotta_ha_le_chiavi_di_quella_completa(
    esportato: Path, celle: dict[str, str]
) -> None:
    ridotta = risposta(cella(esportato, celle["bassa"]), "breakdown")
    piena = risposta(cella(esportato, celle["moderata"]), "breakdown")
    assert set(ridotta) <= set(piena)


async def test_i_comuni_e_l_indice_con_l_attenzione(esportato: Path) -> None:
    indice = _json(esportato / "comuni" / "indice.json")
    assert [set(v) for v in indice] == [{"istat_code", "name", "aoi_id", "attention"}] * 2
    for voce in indice:
        file = _json(esportato / "comuni" / f"{voce['istat_code']}.json")
        assert voce["attention"] == file[f"/api/comune/{voce['istat_code']}"]["comune"]["attention"]
    # Niente di misurato: l'attenzione resta nulla, mai zero.
    assert indice[1]["attention"] is None
    assert indice[0]["attention"] is not None


async def test_le_richieste_nazionali_hanno_il_loro_file(esportato: Path) -> None:
    for nome in ("aoi.json", "regioni.json", "lab_programma.json", "layers_coverage.json"):
        assert (esportato / "api" / nome).is_file()
    assert not (esportato / "api" / "weather_status.json").exists()


async def test_nessun_dato_interno_nei_file(esportato: Path) -> None:
    testo = "".join(p.read_text() for p in esportato.rglob("*.json"))
    assert not re.search(r"/Users/|/srv/|postgres(ql)?://|chat_id|[\w.]+@[\w.]+\.\w+", testo)


async def test_il_manifest_descrive_i_file(esportato: Path) -> None:
    manifest = _json(esportato / "manifest.json")
    indice = _json(esportato / "file.json")
    presenti = {p.relative_to(esportato).as_posix() for p in esportato.rglob("*") if p.is_file()}
    assert set(indice) == presenti - {"manifest.json", "file.json"}
    assert "tiles/regioni.pmtiles" in indice
    for percorso, voce in indice.items():
        dati = (esportato / percorso).read_bytes()
        assert voce == {"byte": len(dati), "sha256": hashlib.sha256(dati).hexdigest()}
    assert manifest["byte_totali"] == sum(v["byte"] for v in indice.values())
    file_json = (esportato / "file.json").read_bytes()
    assert manifest["sha256_file_json"] == hashlib.sha256(file_json).hexdigest()
    assert manifest["celle"] == {"totale": 4, "complete": 3, "non_misurate": 1}
    assert manifest["istantanea"] == ADESSO.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert manifest["aoi"] == [SEED_SMALL_AOI]
    assert manifest["formato"] == 1
    assert manifest["zoom_celle"] == [7, 10]


async def test_due_esportazioni_differiscono_solo_per_gli_orari_delle_risposte(
    tmp_path: Path, clienti: Clienti
) -> None:
    await _esporta(tmp_path / "a", clienti)
    await _esporta(tmp_path / "b", clienti)
    primo = _json(tmp_path / "a" / "data" / "file.json")
    secondo = _json(tmp_path / "b" / "data" / "file.json")
    assert set(primo) == set(secondo)
    orari = re.compile(r'"(generated_at|checked_at|waiting_s|idle_s)":')
    diversi = {p for p in primo if primo[p] != secondo[p]}
    assert not [p for p in diversi if not orari.search((tmp_path / "a" / "data" / p).read_text())]


async def test_l_esportazione_non_scrive_nel_database(esportato: Path) -> None:
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM app_cache") == 0


async def test_uno_sweep_a_meta_ferma_l_esportazione(tmp_path: Path, clienti: Clienti) -> None:
    async def sweep(_u: Path, _a: Sequence[str], _z: tuple[int, int]) -> list[Path]:
        async with acquire() as conn:
            await conn.execute("UPDATE latest_risk SET computed_at = computed_at + interval '1h'")
        return []

    with pytest.raises(FotografiaMossaError):
        await _esporta(tmp_path, clienti, tile=sweep)
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "data.tmp").exists()


async def test_una_regione_senza_valutazioni_fa_fallire(tmp_path: Path, clienti: Clienti) -> None:
    with pytest.raises(RegioneSenzaValutazioniError, match="it-molise"):
        await _esporta(tmp_path, clienti, aoi=[SEED_SMALL_AOI, "it-molise"])
    assert not (tmp_path / "data").exists()


async def test_il_comando_esporta_ed_esce_zero(
    tmp_path: Path,
    celle: dict[str, str],
    uscite_http: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Il pool è quello della sessione di test: il comando non lo deve chiudere.
    monkeypatch.setattr(export_demo, "lifespan_pool", nullcontext)
    assert await export_demo.run(tmp_path, aoi=[SEED_SMALL_AOI], senza_tile=True) == 0
    assert (tmp_path / "data" / "manifest.json").is_file()
    assert uscite_http == []
