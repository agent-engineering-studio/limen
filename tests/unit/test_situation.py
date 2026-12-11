"""La situazione di un comune (#768): costruttore puro, contratto JSON, endpoint."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.config.settings import Settings
from limen.core import situation as sit

NOW = datetime(2026, 12, 8, 10, tzinfo=UTC)
SCHEMA_PATH = Path(__file__).parents[2] / "docs" / "contracts" / "situation-1.1.schema.json"

COMUNE: dict[str, Any] = {
    "istat_code": "063049",
    "name": "Napoli",
    "aoi_id": "it-campania",
    "attention": 0.62,
    "forecast_attention": 0.9,
    "hazards": {
        "landslide": {"class": "Moderate", "score": 0.44, "measured": True},
        "flood": {"class": "None", "score": 0.0, "measured": False},
        "wildfire": {"class": "Low", "score": 0.12, "measured": True},
    },
    "forecast": {
        "landslide": {
            "class": "High",
            "score": 0.61,
            "horizon_h": 48,
            "target_at": "2026-12-10T00:00:00+00:00",
            "priority": 0.8,
        }
    },
    "allerta_ufficiale": {
        "zona": "Camp-3",
        "emesso": datetime(2026, 12, 8, 6, tzinfo=UTC),
        "oggi": {"valido": "2026-12-08", "livello": 1},
        "domani": {"valido": "2026-12-09", "livello": 2},
    },
    "esposizione_ispra": {
        "pop_residenti": 909048,
        "pop_frana_p3p4": 12000,
        "pop_idraulica_p2": 3400,
        "aggiornato": "2026-11-30",
        "licenza": "CC BY 4.0",
        "attribuzione": "ISPRA, IdroGEO",
    },
}
TIMING = {
    "landslide": {
        "computed_at": datetime(2026, 12, 8, 9, tzinfo=UTC),
        "forecast_run_at": datetime(2026, 12, 8, 2, tzinfo=UTC),
        "forecast_unmeasured_cells": 0,
    },
    "flood": {
        "computed_at": datetime(2026, 12, 8, 9, tzinfo=UTC),
        "forecast_run_at": None,
        "forecast_unmeasured_cells": 3,
    },
}
EVENTS = [
    {
        "slug": "2026-11-20-frana-napoli",
        "hazard": "landslide",
        "esito": "anticipata",
        "evento_at": datetime(2026, 11, 20, 14, tzinfo=UTC),
        "luogo": "Napoli, Camaldoli",
        "source_urls": ["https://notizie.example.it/frana"],
    }
]


def build(**kw: Any) -> sit.Situation:
    args: dict[str, Any] = {
        "now": NOW,
        "base_url": "https://limen.example.it",
        "events_window_days": 365,
        "limen_version": "0.0.0+test",
    }
    args.update(kw)
    return sit.build_situation(COMUNE, TIMING, EVENTS, **args)


def test_non_misurato_esce_senza_classe_ne_punteggio() -> None:
    flood = next(h for h in build().hazards if h.hazard == "flood")
    assert flood.current.measured is False
    assert flood.current.level is None and flood.current.score is None


def test_copia_le_classi_senza_calcolarle() -> None:
    s = build()
    frana = next(h for h in s.hazards if h.hazard == "landslide")
    assert (frana.current.level, frana.current.score) == ("Moderate", 0.44)
    assert frana.forecast_72h is not None
    assert (frana.forecast_72h.level, frana.forecast_72h.horizon_h) == ("High", 48)
    assert frana.current.computed_at == TIMING["landslide"]["computed_at"]
    assert s.attention == 0.62 and s.forecast_attention == 0.9


def test_senza_previsione_la_nota_dice_la_regola() -> None:
    flood = next(h for h in build().hazards if h.hazard == "flood")
    assert flood.forecast_72h is None
    assert "da Moderato in su" in flood.forecast_note
    assert "3 celle previste non misurate" in flood.forecast_note


def test_attribuzione_copernicus_solo_per_alluvione() -> None:
    s = build()
    per = {h.hazard: h.attribution for h in s.hazards}
    assert per["flood"] == (
        "Contains modified Copernicus Emergency Management Service information, 2026"
    )
    assert per["landslide"] is None and per["wildfire"] is None
    assert per["flood"] in s.attributions


def test_fonti_avvertenza_e_eventi() -> None:
    s = build()
    assert s.disclaimer == sit.DISCLAIMER
    assert "non è un sistema di allertamento ufficiale" in s.disclaimer
    url = {f.url for f in s.sources}
    assert sit.DPC_SOURCE_URL in url and sit.ISPRA_SOURCE_URL in url
    assert s.object.url == "https://limen.example.it/#/workspace/dossier/063049"
    assert s.verified_events[0].source_urls == ["https://notizie.example.it/frana"]
    assert s.official_alert is not None and s.official_alert.tomorrow is not None
    assert s.official_alert.tomorrow.level == 2


def test_link_opendecision_solo_se_configurato(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENDECISION__PUBLIC_URL", "")
    assert sit.opendecision_link(Settings(), istat_code="063049", label="X", url="u") is None
    monkeypatch.setenv("OPENDECISION__PUBLIC_URL", "https://od.example.it/")
    monkeypatch.setenv("OPENDECISION__APP_ID", "limen")
    link = sit.opendecision_link(
        Settings(),
        istat_code="063049",
        label="Reggio nell'Emilia & co",
        url="https://limen.example.it/#/workspace/dossier/063049",
    )
    assert link is not None
    parts = urlsplit(link)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://od.example.it/nuova"
    q = parse_qs(parts.query)
    assert q["app"] == ["limen"] and q["kind"] == ["comune"] and q["id"] == ["063049"]
    assert q["label"] == ["Reggio nell'Emilia & co"]
    assert q["url"] == ["https://limen.example.it/#/workspace/dossier/063049"]
    assert " " not in link


def test_base_url_preferisce_quello_pubblico(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUBBLICO__URL", "")
    monkeypatch.setenv("ALERT__MAP_BASE_URL", "http://localhost:5173")
    assert sit.public_base_url(Settings()) == "http://localhost:5173"
    monkeypatch.setenv("PUBBLICO__URL", "https://limen.example.it/")
    assert sit.public_base_url(Settings()) == "https://limen.example.it"


# --- contratto --------------------------------------------------------------


def test_lo_schema_pubblicato_e_quello_del_modello() -> None:
    """Cambiare la forma della situazione è una scelta: rigenera lo schema e,
    se rompe i consumatori, cambia versione."""
    pubblicato = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert pubblicato == json.loads(json.dumps(sit.situation_schema()))
    assert pubblicato["title"] == "limen.situation 1.1"


def test_una_situazione_rispetta_lo_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(build().model_dump(mode="json"), schema)
    vuota = sit.build_situation(
        {**COMUNE, "forecast": {}, "allerta_ufficiale": None, "esposizione_ispra": None},
        {},
        [],
        now=NOW,
        base_url="http://localhost:5173",
        events_window_days=30,
        limen_version="x",
    )
    jsonschema.validate(vuota.model_dump(mode="json"), schema)


def test_lo_schema_rifiuta_un_campo_in_piu() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    doc = build().model_dump(mode="json")
    doc["raccomandazione"] = "evacuare"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(doc, schema)


# --- endpoint ---------------------------------------------------------------


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    from limen.api.endpoints import situation as ep

    async def _load(istat_code: str, **_: Any) -> sit.Situation | None:
        return build() if istat_code == "063049" else None

    monkeypatch.setattr(ep.situation_core, "load_situation", _load)

    class _Deps:
        settings = Settings()
        cache = None

    app = FastAPI()
    app.state.deps = _Deps()
    app.include_router(ep.router)
    return TestClient(app)


def test_endpoint_situazione(client: TestClient) -> None:
    r = client.get("/api/situation/063049")
    assert r.status_code == 200
    body = r.json()
    assert body["format"] == "limen.situation" and body["version"] == "1.1"
    assert body["object"] == {
        "kind": "comune",
        "id": "063049",
        "label": "Napoli",
        "url": "https://limen.example.it/#/workspace/dossier/063049",
        "area": {"istat_code": "063049", "polygon": None, "circle": None},
    }


def test_endpoint_404_e_codice_non_valido(client: TestClient) -> None:
    assert client.get("/api/situation/999999").status_code == 404
    assert client.get("/api/situation/abc").status_code == 422


def test_endpoint_schema(client: TestClient) -> None:
    r = client.get("/api/situation/schema")
    assert r.status_code == 200
    assert r.json()["title"] == "limen.situation 1.1"


# --- cella e regione (1.1, #618) ---------------------------------------------

CELL_ID = "it-sit|0|1"
CELL: dict[str, Any] = {
    "id": CELL_ID,
    "aoi_id": "it-sit",
    "lon": 1.55,
    "lat": 0.5,
    "polygon": [[1.5, 0.4], [1.5, 0.6], [1.6, 0.6], [1.6, 0.4], [1.5, 0.4]],
    "hazards": {
        "landslide": {
            "measured": True,
            "class": "High",
            "score": 0.67,
            "cells": 1,
            "unmeasured_cells": 0,
        },
        "wildfire": {
            "measured": False,
            "class": None,
            "score": None,
            "cells": 1,
            "unmeasured_cells": 1,
        },
    },
    "forecast": {
        "landslide": {
            "class": "VeryHigh",
            "score": 0.81,
            "horizon_h": 24,
            "target_at": "2026-12-09T10:00:00+00:00",
        }
    },
    "timing": {
        "landslide": {
            "computed_at": datetime(2026, 12, 8, 9, tzinfo=UTC),
            "forecast_run_at": datetime(2026, 12, 8, 2, tzinfo=UTC),
            "forecast_unmeasured_cells": 0,
        },
        "wildfire": {
            "computed_at": None,
            "forecast_run_at": None,
            "forecast_unmeasured_cells": 2,
        },
    },
}
AOI: dict[str, Any] = {
    "id": "it-sit",
    "name": "Situlandia",
    "circle": {"lon": 1.0, "lat": 1.0, "radius_km": 157.3},
    "hazards": {
        "landslide": {
            "measured": True,
            "class": "Moderate",
            "score": 0.44,
            "cells": 2,
            "unmeasured_cells": 1,
        },
        "flood": {
            "measured": False,
            "class": None,
            "score": None,
            "cells": 2,
            "unmeasured_cells": 2,
        },
    },
    "forecast": {},
    "timing": {},
}


def build_area(kind: Any, area: dict[str, Any] | None = None) -> sit.Situation:
    return sit.build_area_situation(
        kind,
        area or (CELL if kind == "cell" else AOI),
        now=NOW,
        base_url="https://limen.example.it",
        limen_version="0.0.0+test",
    )


def test_cella_misurata_e_non_misurata() -> None:
    s = build_area("cell")
    assert s.object.kind == "cell" and s.object.id == CELL_ID and s.aoi_id == "it-sit"
    assert s.object.url == (
        "https://limen.example.it/#/dashboard?cella=it-sit%7C0%7C1&lon=1.55000&lat=0.50000"
    )
    assert s.object.area is not None and s.object.area.polygon is not None
    assert s.object.area.polygon[0] == (1.5, 0.4) and s.object.area.circle is None
    per = {h.hazard: h for h in s.hazards}
    frana = per["landslide"]
    assert (frana.current.level, frana.current.score) == ("High", 0.67)
    # Il conteggio delle celle è della regione, non di una cella.
    assert frana.current.cells is None and frana.current.unmeasured_cells is None
    assert frana.forecast_72h is not None and frana.forecast_72h.level == "VeryHigh"
    fuoco = per["wildfire"]
    assert fuoco.current.measured is False
    assert fuoco.current.level is None and fuoco.current.score is None
    assert fuoco.forecast_unmeasured_cells == 2 and "non è misurata" in fuoco.forecast_note
    # Niente di comunale: null, non una lista vuota che direbbe «nessuno».
    assert s.attention is None and s.verified_events is None
    assert s.official_alert is None and s.exposure is None


def test_regione_conta_le_celle_senza_dato() -> None:
    s = build_area("aoi")
    assert s.object.kind == "aoi" and s.object.label == "Situlandia"
    assert s.object.url == "https://limen.example.it/#/regioni/it-sit"
    assert s.object.area is not None and s.object.area.circle is not None
    assert s.object.area.circle.radius_km == 157.3
    per = {h.hazard: h for h in s.hazards}
    assert (per["landslide"].current.cells, per["landslide"].current.unmeasured_cells) == (2, 1)
    acqua = per["flood"]
    assert acqua.current.measured is False and acqua.current.level is None
    assert acqua.current.unmeasured_cells == 2
    assert "della regione" in acqua.forecast_note
    assert acqua.attribution is not None and acqua.attribution in s.attributions


def test_previsione_non_misurata_della_cella_non_si_legge_calma() -> None:
    """Senza picco e con la sola riga non misurata, la nota non dice «sotto Moderato»."""
    fuoco = next(h for h in build_area("cell").hazards if h.hazard == "wildfire")
    assert fuoco.forecast_72h is None
    assert fuoco.forecast_note == sit.FORECAST_NOTE_UNMEASURED_CELL
    assert "da Moderato in su" not in fuoco.forecast_note


def test_senza_righe_previsionali_la_nota_non_conferma_la_quiete() -> None:
    acqua = next(h for h in build_area("aoi").hazards if h.hazard == "flood")
    assert sit.FORECAST_NOTE_NO_ROWS in acqua.forecast_note


def test_cella_e_regione_rispettano_lo_schema() -> None:
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    for kind in ("cell", "aoi"):
        jsonschema.validate(build_area(kind).model_dump(mode="json"), schema)


@pytest.mark.parametrize(
    ("kind", "object_id"),
    [("comune", CELL_ID), ("cell", "063049"), ("aoi", "063049"), ("cell", "it-sit|a|1")],
)
def test_id_valido_per_tipo(kind: str, object_id: str) -> None:
    with pytest.raises(ValueError, match="id non valido"):
        sit.SituationObject.model_validate(
            {"kind": kind, "id": object_id, "label": "x", "url": "u"}
        )


async def test_oggetto_sconosciuto_o_di_altro_tipo(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.data.repos import situation_repo

    async def _niente(_: str) -> None:
        return None

    monkeypatch.setattr(situation_repo, "cell_situation", _niente)
    assert await sit.load_object_situation("cell", "it-x|9|9", settings=Settings()) is None
    assert await sit.load_object_situation("dataset", "abc", settings=Settings()) is None
    assert await sit.load_object_situation("cell", "../etc", settings=Settings()) is None


@pytest.fixture
def area_client(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> TestClient:
    from limen.data.repos import situation_repo

    async def _cell(cell_id: str) -> dict[str, Any] | None:
        return CELL if cell_id == CELL_ID else None

    async def _aoi(aoi_id: str) -> dict[str, Any] | None:
        return AOI if aoi_id == "it-sit" else None

    monkeypatch.setattr(situation_repo, "cell_situation", _cell)
    monkeypatch.setattr(situation_repo, "aoi_situation", _aoi)
    return client


def test_endpoint_cella(area_client: TestClient) -> None:
    r = area_client.get("/api/situation/cell/it-sit%7C0%7C1")
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "1.1" and body["object"]["kind"] == "cell"
    fuoco = next(h for h in body["hazards"] if h["hazard"] == "wildfire")
    assert fuoco["current"]["measured"] is False and fuoco["current"]["level"] is None
    assert area_client.get("/api/situation/cell/it-sit%7C9%7C9").status_code == 404
    assert area_client.get("/api/situation/cell/non-una-cella").status_code == 422


def test_endpoint_regione(area_client: TestClient) -> None:
    r = area_client.get("/api/situation/aoi/it-sit")
    assert r.status_code == 200 and r.json()["object"]["kind"] == "aoi"
    assert r.json()["verified_events"] is None
    assert area_client.get("/api/situation/aoi/it-nessuna").status_code == 404
    assert area_client.get("/api/situation/aoi/IT_X").status_code == 422


def test_endpoint_cap(area_client: TestClient) -> None:
    for path in (
        "/api/situation/cap/cell/it-sit%7C0%7C1",
        "/api/situation/cap/aoi/it-sit",
        "/api/situation/cap/comune/063049",
    ):
        r = area_client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("application/cap+xml")
        assert r.content.startswith(b"<?xml")
    assert area_client.get("/api/situation/cap/cell/it-sit%7C9%7C9").status_code == 404
    assert area_client.get("/api/situation/cap/comune/999999").status_code == 404
    assert area_client.get("/api/situation/cap/dataset/abc").status_code == 422


# --- cache della regione ----------------------------------------------------


class _MemCache:
    def __init__(self, *, fail: bool = False) -> None:
        self.data: dict[str, Any] = {}
        self.ttls: list[int] = []
        self.fail = fail

    async def get_json(self, key: str) -> Any | None:
        if self.fail:
            raise RuntimeError("cache giù")
        return self.data.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        if self.fail:
            raise RuntimeError("cache giù")
        self.data[key] = value
        self.ttls.append(ttl_seconds)

    async def delete(self, key: str) -> None:
        self.data.pop(key, None)


@pytest.fixture
def aoi_repo(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.data.repos import situation_repo

    state: dict[str, Any] = {"calls": 0, "sweep": datetime(2026, 12, 8, 9, tzinfo=UTC)}

    async def _aoi(aoi_id: str) -> dict[str, Any] | None:
        state["calls"] += 1
        return AOI if aoi_id == "it-sit" else None

    async def _latest() -> Any:
        if isinstance(state["sweep"], Exception):
            raise state["sweep"]
        return state["sweep"]

    monkeypatch.setattr(situation_repo, "aoi_situation", _aoi)
    monkeypatch.setattr(situation_repo, "latest_computed_at", _latest)
    return state


async def test_regione_in_cache_hit_e_miss(aoi_repo: dict[str, Any]) -> None:
    cache = _MemCache()
    prima = await sit.cached_aoi_situation(cache, "it-sit", settings=Settings())
    seconda = await sit.cached_aoi_situation(cache, "it-sit", settings=Settings())
    assert prima is not None and seconda is not None
    assert aoi_repo["calls"] == 1
    assert cache.ttls == [sit.AOI_CACHE_TTL_SECONDS]
    assert seconda.model_dump(mode="json") == prima.model_dump(mode="json")
    # Una regione che non c'è non si salva.
    assert await sit.cached_aoi_situation(cache, "it-nessuna", settings=Settings()) is None
    assert len(cache.data) == 1


async def test_regione_uno_sweep_nuovo_invalida(aoi_repo: dict[str, Any]) -> None:
    cache = _MemCache()
    await sit.cached_aoi_situation(cache, "it-sit", settings=Settings())
    aoi_repo["sweep"] = datetime(2026, 12, 8, 10, tzinfo=UTC)
    await sit.cached_aoi_situation(cache, "it-sit", settings=Settings())
    assert aoi_repo["calls"] == 2
    await sit.cached_aoi_situation(cache, "it-sit", settings=Settings())
    assert aoi_repo["calls"] == 2


async def test_regione_senza_cache_si_calcola(aoi_repo: dict[str, Any]) -> None:
    rotta = _MemCache(fail=True)
    assert await sit.cached_aoi_situation(rotta, "it-sit", settings=Settings()) is not None
    assert aoi_repo["calls"] == 1
    # L'ora dello sweep illeggibile, o nessuno sweep ancora: si calcola, non si salva.
    cache = _MemCache()
    aoi_repo["sweep"] = RuntimeError("db giù")
    assert await sit.cached_aoi_situation(cache, "it-sit", settings=Settings()) is not None
    aoi_repo["sweep"] = None
    assert await sit.cached_aoi_situation(cache, "it-sit", settings=Settings()) is not None
    assert aoi_repo["calls"] == 3 and cache.data == {}


async def test_regione_scrittura_fallita_non_rompe(
    aoi_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = _MemCache()

    async def _rotta(key: str, value: Any, *, ttl_seconds: int) -> None:
        raise RuntimeError("disco pieno")

    monkeypatch.setattr(cache, "set_json", _rotta)
    assert await sit.cached_aoi_situation(cache, "it-sit", settings=Settings()) is not None
    assert cache.data == {}
