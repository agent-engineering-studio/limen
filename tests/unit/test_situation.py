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
SCHEMA_PATH = Path(__file__).parents[2] / "docs" / "contracts" / "situation-1.0.schema.json"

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
    assert pubblicato["title"] == "limen.situation 1.0"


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

    app = FastAPI()
    app.state.deps = _Deps()
    app.include_router(ep.router)
    return TestClient(app)


def test_endpoint_situazione(client: TestClient) -> None:
    r = client.get("/api/situation/063049")
    assert r.status_code == 200
    body = r.json()
    assert body["format"] == "limen.situation" and body["version"] == "1.0"
    assert body["object"] == {
        "kind": "comune",
        "id": "063049",
        "label": "Napoli",
        "url": "https://limen.example.it/#/workspace/dossier/063049",
    }


def test_endpoint_404_e_codice_non_valido(client: TestClient) -> None:
    assert client.get("/api/situation/999999").status_code == 404
    assert client.get("/api/situation/abc").status_code == 422


def test_endpoint_schema(client: TestClient) -> None:
    r = client.get("/api/situation/schema")
    assert r.status_code == 200
    assert r.json()["title"] == "limen.situation 1.0"
