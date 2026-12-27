"""``limen export-demo`` su una regione sola, con punteggi scritti a mano."""

from __future__ import annotations

import gzip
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
from limen.cli import satellite_images as comando_foto
from limen.cli.backtest import metriche_report
from limen.cli.provenienza import provenienza
from limen.cli.seed import run as run_seed
from limen.config.settings import Settings
from limen.core.lab import programma
from limen.core.models.hazard import HazardType
from limen.core.satellite_images import FOTO, Acqua, Foto, Serie
from limen.data import satellite_images as archivio
from limen.data.db import acquire, get_pool
from limen.data.object_store.filesystem import FilesystemObjectStore
from limen.data.repos import ciclo_repo, map_views_repo
from limen.demo.esporta import (
    FotografiaMossaError,
    Manifest,
    RegioneSenzaValutazioniError,
    esporta,
)
from limen.demo.risposte import CacheAssente
from limen.demo.tile import VISTE
from limen.integrations._http import SharedHttpClient
from limen.lab_api import rest
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

PERICOLI = ("landslide", "flood", "wildfire")
ADESSO = datetime.now(UTC).replace(microsecond=0)

Clienti = tuple[httpx.AsyncClient, httpx.AsyncClient]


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
        # Altri test ne spengono qualcuno, e la tabella non si azzera.
        await conn.execute("UPDATE hazards SET enabled = true")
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
    file = uscita / "regioni.pmtiles"
    uscita.mkdir()
    file.write_bytes(b"PMTiles")
    return [file]


@pytest.fixture
async def esportato(tmp_path: Path, clienti: Clienti, uscite_http: list[str]) -> Path:
    await _esporta(tmp_path, clienti, tile=_tile_finte)
    assert uscite_http == []
    return tmp_path / "data"


def _testo(file: Path) -> str:
    dati = file.read_bytes()
    return (gzip.decompress(dati) if file.suffix == ".gz" else dati).decode()


def _json(file: Path) -> Any:
    return json.loads(_testo(file))


def cella(data: Path, cell_id: str) -> dict[str, Any]:
    for file in (data / "celle" / SEED_SMALL_AOI).glob("*.json.gz"):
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
        file = _json(esportato / "comuni" / f"{voce['istat_code']}.json.gz")
        assert voce["attention"] == file[f"/api/comune/{voce['istat_code']}"]["comune"]["attention"]
    # Niente di misurato: l'attenzione resta nulla, mai zero.
    assert indice[1]["attention"] is None
    assert indice[0]["attention"] is not None


async def test_le_richieste_nazionali_hanno_il_loro_file(esportato: Path) -> None:
    for nome in ("aoi.json", "regioni.json", "lab_programma.json", "layers_coverage.json"):
        assert (esportato / "api" / nome).is_file()
    assert not (esportato / "api" / "weather_status.json").exists()


async def test_le_foto_satellitari_escono_con_la_loro_scheda(
    tmp_path: Path, clienti: Clienti
) -> None:
    store = FilesystemObjectStore(tmp_path / "oggetti")
    foto = [
        Foto(kind=k, moment=m, file=f"{k}_{m}_20261226T110000.webp" if k == "radar" else None)
        for k, m in FOTO
    ]
    serie = Serie(
        id="20261225-012141-wildfire",
        istat_code="012141",
        name="Sangiano",
        aoi_id="it-lombardia",
        hazard=HazardType.WILDFIRE,
        event_at=ADESSO,
        created_at=ADESSO,
        bounds=(8.5, 45.7, 8.8, 46.0),
        attribution="Contains modified Copernicus Sentinel data 2026",
        images=foto,
        water=Acqua(status="observed", file="water_after_20261226T110000.webp"),
    )
    await archivio.salva(store, serie)
    for nome in serie.file_salvati():
        await archivio.salva_foto(store, serie.id, nome, b"RIFF-prova")
    client, _ = clienti
    app = client._transport.app  # type: ignore[attr-defined]
    app.state.deps = replace(app.state.deps, object_store=store)

    await _esporta(tmp_path / "uscita", clienti, tile=_tile_finte)

    data = tmp_path / "uscita" / "data"
    scheda = _json(data / "api" / "satellite_images.json")
    assert [s["id"] for s in scheda["sets"]] == [serie.id]
    assert set(scheda["sets"][0]["images"][0]) == set(Foto.model_fields)
    cartella = data / "satellite" / serie.id
    assert sorted(p.name for p in cartella.iterdir()) == [
        "radar_after_20261226T110000.webp",
        "radar_before_20261226T110000.webp",
        "water_after_20261226T110000.webp",
    ]
    assert scheda["sets"][0]["water"]["status"] == "observed"
    assert f"satellite/{serie.id}/radar_after_20261226T110000.webp" in _json(data / "file.json")


async def test_una_richiesta_di_foto_alla_volta(reset_db: None) -> None:
    async with comando_foto._da_solo():
        with pytest.raises(comando_foto.RichiestaNonValidaError, match="in corso"):
            async with comando_foto._da_solo():
                pass
    async with comando_foto._da_solo():
        pass


async def test_nessun_dato_interno_nei_file(esportato: Path) -> None:
    testo = "".join(_testo(p) for p in esportato.rglob("*.json*"))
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
    assert manifest["bollettino_dpc"] is False


async def test_gli_esempi_sono_celle_misurate_col_loro_centroide(
    esportato: Path, celle: dict[str, str]
) -> None:
    esempi = _json(esportato / "manifest.json")["esempi"]
    assert set(esempi) == set(PERICOLI)
    assert esempi["landslide"]["cell_id"] == celle["moderata"]
    assert esempi["flood"]["cell_id"] == min(v for k, v in celle.items() if k != "non_misurata")
    async with acquire() as conn:
        punto = await conn.fetchrow(
            "SELECT ST_X(centroid) AS lon, ST_Y(centroid) AS lat FROM grid_cells WHERE id = $1",
            celle["moderata"],
        )
    scheda = risposta(cella(esportato, celle["moderata"]), "breakdown")
    assert esempi["landslide"] == {
        "cell_id": celle["moderata"],
        "lon": round(punto["lon"], 4),
        "lat": round(punto["lat"], 4),
        "score": scheda["score"],
        "level": scheda["level"],
    }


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
    assert not [p for p in diversi if not orari.search(_testo(tmp_path / "a" / "data" / p))]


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


async def test_i_comuni_rimasti_al_giro_prima_fermano_e_il_refresh_li_allinea(
    tmp_path: Path, clienti: Clienti
) -> None:
    async with acquire() as conn:
        await conn.execute("UPDATE latest_risk SET computed_at = computed_at + interval '1h'")
        # Entro cinque minuti dal precedente il refresh normale si salta.
        assert await conn.fetchval("SELECT refresh_mv_latest_risk()") == 0
    assert await ciclo_repo.comuni_indietro()
    with pytest.raises(FotografiaMossaError, match="comuni"):
        await _esporta(tmp_path, clienti)

    await map_views_repo.refresh_after_run()

    assert await ciclo_repo.comuni_indietro() == []
    await _esporta(tmp_path, clienti)


async def test_uno_sweep_all_inizio_si_scopre_prima_delle_tile(
    tmp_path: Path, clienti: Clienti, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def comuni(*_: object) -> None:
        async with acquire() as conn:
            await conn.execute("UPDATE latest_risk SET computed_at = computed_at + interval '1h'")

    async def tile(_u: Path, _a: Sequence[str], _z: tuple[int, int]) -> list[Path]:
        raise AssertionError("le tile non andavano scritte")

    monkeypatch.setattr("limen.demo.esporta._comuni", comuni)
    with pytest.raises(FotografiaMossaError):
        await _esporta(tmp_path, clienti, tile=tile)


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
    assert await export_demo.run(tmp_path, aoi=[SEED_SMALL_AOI], senza_tile=False) == 0
    indice = _json(tmp_path / "data" / "file.json")
    assert {f"tiles/{v}.pmtiles" for v in VISTE} <= set(indice)
    assert uscite_http == []


async def _riempi_il_laboratorio() -> None:
    """Righe con la forma vera di ogni tabella; ``SEGRETO`` dove non deve uscire."""
    punteggio = {"soglia": 0.5, "recall": 0.7, "precisione": 0.4, "fuori_serie": 1}
    intervallo = {"stima": 0.1, "basso": 0.0, "alto": 0.2}
    motore = {
        "soglia_calibrata": 0.5,
        "budget_calibrazione": {"budget": 3, "non_misurati": 1},
        "a_carico": {**punteggio, "colti_con_anticipo": {"1": 2}},
        "recall_a_carico": intervallo,
        "pubblica": {**punteggio, "colti_con_anticipo": {"1": 2}},
        "recall_pubblica": intervallo,
        "note": ["poche prove"],
    }
    backtest_frane = metriche_report(
        aoi_id=SEED_SMALL_AOI,
        start=ADESSO,
        end=ADESSO,
        motore="deterministic",
        configurazione="base",
        cells_scored=4,
        truth_events=1,
        alerts_total=2,
        hits=1,
        false_alarms=1,
        misses=0,
        hit_rate=1.0,
        far=0.5,
        mean_lead=3.0,
        quota_allertate=0.1,
        a_carico=(0.5, 0.1, 1),
        comuni=None,
        metro_comuni=None,
    )
    corse = {
        "backtest": backtest_frane,
        "production-check": {"aoi": ["a", "b"], "per_comune": {"altro": {"x": 1}}},
        "benchmark": {
            "pericolo": "landslide",
            "manifest": "SEGRETO.json",
            "champion": "v1",
            "giorni_prova": ["2026-01-01", "2026-02-01", 31],
            "motori": {"v1": motore},
            "confronti": {"v2": {"differenza": intervallo, "non_regredisce": None}},
            "gate": {"v2": {"outcome": "NO-GO", "checks": {"SEGRETO": 1}, "reasons": ["load"]}},
        },
    }
    origine = {**provenienza(), "comando": "limen SEGRETO", "ambiente": {"SEGRETO": "1"}}
    async with acquire() as conn:
        for comando, metriche in corse.items():
            esperimento = await conn.fetchval(
                """
                INSERT INTO esperimenti (nome, comando, hazard_type, issue, stato, iniziato_at,
                                         finito_at, metriche, provenienza, report, errore,
                                         parametri, argomenti, runner, decisione, decisione_at)
                VALUES ($1, $1, 'landslide', $4, 'finito', now(), now(), $2::jsonb, $3::jsonb,
                        'SEGRETO', 'SEGRETO', '{"LIMEN_X": "SEGRETO"}', '{SEGRETO}', 'SEGRETO',
                        'NO-GO', now())
                RETURNING id
                """,
                comando,
                json.dumps(metriche),
                json.dumps(origine),
                programma().issue[0].numero,
            )
            await conn.execute(
                """
                INSERT INTO esperimenti_tentativi (esperimento_id, numero, stato, runner,
                                                   cartella, finito_at, errore, metriche,
                                                   provenienza, risorse)
                VALUES ($1, 1, 'finito', 'SEGRETO', 'SEGRETO', now(), 'SEGRETO', $2::jsonb,
                        $3::jsonb, '{"max_rss_mb": 10}')
                """,
                esperimento,
                json.dumps(metriche),
                json.dumps(origine),
            )
        await conn.execute(
            """
            INSERT INTO lab_planner_sessions (hazard_type, proposer, model, outcome, errors)
            VALUES ('flood', 'model', 'm', 'call_error', '["call: SEGRETO"]')
            """
        )
        await conn.execute(
            """
            INSERT INTO lab_proposte (hazard_type, comando, parametri, identita, nome, ipotesi,
                                      spazio_sha256, stato, deciso_da, deciso_at)
            VALUES ('flood', 'backtest', '{}', 'i', 'n', '{}', 's', 'rifiutata', 'SEGRETO', now())
            """
        )
        await conn.execute("UPDATE lab_control SET paused = true, changed_by = 'cli:SEGRETO'")
        await conn.execute(
            """
            INSERT INTO lab_parameter_audit (hazard_type, kind, action, dry_run, actor, reasons,
                                             checks)
            VALUES ('landslide', 'alert_rule', 'hold', true, 'cli:SEGRETO: nota', '["evidence"]',
                    '{"SEGRETO": true}')
            """
        )


async def test_il_laboratorio_pieno_esce_senza_dati_interni(
    tmp_path: Path, clienti: Clienti
) -> None:
    await _riempi_il_laboratorio()
    try:
        await _esporta(tmp_path, clienti)
    finally:
        async with acquire() as conn:
            await conn.execute("UPDATE lab_control SET paused = false, changed_by = 'init'")
    data = tmp_path / "data"
    esperimenti = _json(data / "api" / "lab_esperimenti.json")["esperimenti"]
    assert len(esperimenti) == 3
    assert {e["metriche"].get("pericolo") for e in esperimenti} == {None}
    benchmark = _json(data / "api" / "lab_benchmark.json")["benchmark"][0]["metriche"]
    assert benchmark["motori"]["v1"]["a_carico"]["recall"] == 0.7
    assert benchmark["gate"]["v2"]["reasons"] == ["load"]
    assert _json(data / "api" / "lab_stato.json")["control"]["paused"] is True
    assert _json(data / "api" / "lab_applicazioni.json")["audit"][0]["reasons"] == ["evidence"]
    assert not [p for p in data.rglob("*.json*") if "SEGRETO" in _testo(p)]
