"""L'atlante degli eventi verificati (#845): stessa diagnosi di
``limen failure-report``, anticipo come intervallo sulle date incerte, allerte
senza evento come candidati, in ``app_cache`` con un TTL."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import events_atlas as ep
from limen.config.settings import Settings
from limen.core import event_atlas as atlas
from limen.core.failure_intelligence import DiagnosisParams
from limen.core.models.hazard import HazardType
from limen.core.scoring.regional_thresholds import load_hazard_thresholds
from limen.data.repos import failure_intelligence_repo as repo

_T = datetime(2026, 11, 19, 11, tzinfo=UTC)
_NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)

LODI: dict[str, Any] = {
    "mapped": True,
    "fluvial": 0.0,
    "pluvial": 0.048251114517338746,
    "rain_mm": 42.911031913757334,
    "susceptibility": 0.8,
    "discharge_ratio": 1.4431423611111112,
    "rain_observed_mm": 4.211031913757324,
    "months_since_fire": None,
    "rain_threshold_mm": 40.0,
    "rain_saturation_mm": 120.0,
    "rain_observed_years": 1.0,
    "post_fire_multiplier": 1.0,
    "pluvial_susceptibility": 0.8,
}


def _misura(fondo: str | None, corse: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "evento": _T.isoformat(),
        "storico_dal": "2026-11-06T00:00:00+00:00",
        "partizioni_dal": "2026-11-06",
        "celle": 11,
        "fondo_classe_max": fondo,
        "classe_prevista_max": max((c["classe"] for c in corse), default=None),
        "adesso_picco": None,
        "corse": corse,
    }


def _corsa(ore_prima: int, classe: str, score: float) -> dict[str, Any]:
    return {
        "run_at": (_T - timedelta(hours=ore_prima)).isoformat(),
        "classe": classe,
        "score": score,
        "cella": "c1",
        "horizon_h": ore_prima,
        "fattori": LODI,
    }


def _evento(slug: str, esito: str, misura: dict[str, Any], **kw: Any) -> repo.EventRow:
    base: dict[str, Any] = {
        "slug": slug,
        "hazard": HazardType.FLOOD,
        "esito": esito,
        "evento_at": _T,
        "luogo": "Lodi",
        "comuni": ("098031",),
        "precisione_ora": "T1",
        "precisione_luogo": "P10",
        "misura": misura,
        "regione": "Lombardia",
        "lon": 9.5,
        "lat": 45.3,
        "fonti": (
            {"testata": "Il Giorno", "titolo": "Allagamenti", "url": "https://x.it/a"},
            {"ente": "ISPRA", "licenza": "CC-BY-4.0", "id": "1"},
        ),
    }
    base.update(kw)
    return repo.EventRow(**base)


def _allerta() -> repo.AlertRow:
    return repo.AlertRow(
        hazard=HazardType.FLOOD,
        istat="098001",
        comune="Abbadia Cerreto",
        day=date(2026, 12, 1),
        cell="c9",
        dispatched_at=datetime(2026, 12, 1, 6, tzinfo=UTC),
        score=0.72,
        level="High",
        factors=LODI,
        factors_at=datetime(2026, 12, 1, 5, tzinfo=UTC),
        factors_score=0.8 * LODI["pluvial"],
        lon=9.6,
        lat=45.31,
    )


def _soglie() -> dict[HazardType, Any]:
    return {h: load_hazard_thresholds(h) for h in HazardType}


def _costruisci(
    events: list[repo.EventRow],
    alerts: list[repo.AlertRow],
    vicini: dict[str, repo.NeighbourPeak] | None = None,
) -> dict[str, Any]:
    ev_d, al_d = atlas.diagnose_rows(events, vicini or {}, alerts, _soglie(), DiagnosisParams())
    return atlas.build_atlas(
        events,
        alerts,
        ev_d,
        al_d,
        generated_at=_NOW,
        events_from=_NOW - timedelta(days=365),
        alerts_from=_NOW - timedelta(days=30),
    )


def test_an_ahead_event_carries_its_lead_above_background() -> None:
    m = _misura("Low", [_corsa(30, "High", 0.6), _corsa(70, "Low", 0.2)])
    a = _costruisci([_evento("e1", "anticipata", m)], [])
    [e] = a["events"]
    assert e["outcome"] == "ahead"
    # La corsa Bassa a 70 h è il fondo: l'anticipo è quello dell'Alto, 30 h.
    assert e["lead"] == {"hours": 30, "min_hours": 30, "max_hours": 30, "class": "High"}
    assert e["diagnosis"]["kind"] == "hit"


def test_an_uncertain_date_gives_a_lead_interval_not_a_number() -> None:
    m = _misura("Low", [_corsa(30, "High", 0.6)])
    [e] = _costruisci([_evento("e1", "anticipata", m, precisione_ora="T3")], [])["events"]
    assert (e["lead"]["min_hours"], e["lead"]["max_hours"]) == (18, 42)


def test_a_missed_event_says_why_with_the_failure_intelligence_cause() -> None:
    corsa = _corsa(24, "None", 0.8 * LODI["pluvial"])
    m = _misura("None", [corsa])
    vicino = repo.NeighbourPeak(
        cell="c2", cls="High", score=0.6, distance_km=4.0, run_at=_T, horizon_h=24
    )
    [e] = _costruisci([_evento("e2", "mancata", m)], [], {"e2": vicino})["events"]
    assert e["outcome"] == "missed" and e["lead"] is None
    d = e["diagnosis"]
    assert d["kind"] == "missed"
    assert d["cause"] == "trigger_below_threshold"
    assert d["trigger_name"] == "pluvial"
    assert "neighbour_above" in d["flags"]


def test_sources_keep_press_and_authority_apart() -> None:
    [e] = _costruisci([_evento("e3", "mancata", _misura("None", []))], [])["events"]
    assert [(s["kind"], s["label"], s["licence"]) for s in e["sources"]] == [
        ("press", "Il Giorno", None),
        ("authority", "ISPRA", "CC-BY-4.0"),
    ]


def test_alerts_without_event_are_candidates_with_their_driver() -> None:
    a = _costruisci([], [_allerta()])
    [al] = a["alerts_without_event"]
    assert al["id"] == "flood:098001:2026-12-01"
    assert al["diagnosis"]["kind"] == "alert_without_event"
    assert al["diagnosis"]["cause"] == "trigger_driven"
    assert "stale_factors" in al["diagnosis"]["flags"]
    flood = next(c for c in a["counts"] if c["hazard"] == "flood")
    assert (flood["events"], flood["alerts_without_event"]) == (0, 1)


def test_counts_carry_the_denominator() -> None:
    m = _misura("None", [])
    a = _costruisci(
        [
            _evento("a", "mancata", m),
            _evento("b", "non_verificabile", {**m, "celle": 0}),
            _evento("c", "contemporanea", m),
        ],
        [],
    )
    flood = next(c for c in a["counts"] if c["hazard"] == "flood")
    assert flood == {
        "hazard": "flood",
        "events": 3,
        "ahead": 0,
        "same_time": 1,
        "missed": 1,
        "not_verifiable": 1,
        "alerts_without_event": 0,
    }


class _Cache:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.ttl: int | None = None

    async def get_json(self, key: str) -> Any | None:
        return self.store.get(key)

    async def set_json(self, key: str, value: Any, *, ttl_seconds: int) -> None:
        self.store[key] = value
        self.ttl = ttl_seconds

    async def delete(self, key: str) -> None:
        self.store.pop(key, None)


def _finte_letture(monkeypatch: pytest.MonkeyPatch, chiamate: dict[str, Any]) -> None:
    m = _misura("Low", [_corsa(30, "High", 0.6)])

    async def _eventi(*, dal: datetime | None, al: datetime | None) -> list[repo.EventRow]:
        chiamate["eventi"] = (dal, al)
        return [
            _evento("vecchio", "mancata", _misura("None", []), evento_at=_NOW - timedelta(days=90)),
            _evento("nuovo", "anticipata", m, evento_at=_NOW - timedelta(days=2)),
        ]

    async def _vicini(
        slugs: list[str], *, radius_km: float, tolerance_h: int
    ) -> dict[str, repo.NeighbourPeak]:
        chiamate["vicini"] = slugs
        return {}

    async def _allerte(*, dal: datetime, al: datetime) -> list[repo.AlertRow]:
        chiamate["allerte"] = (dal, al)
        return [_allerta()]

    monkeypatch.setattr(repo, "verified_events", _eventi)
    monkeypatch.setattr(repo, "neighbour_peaks", _vicini)
    monkeypatch.setattr(repo, "alerts_without_event", _allerte)


async def test_load_bounds_every_read(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate: dict[str, Any] = {}
    _finte_letture(monkeypatch, chiamate)
    await atlas.load_atlas(days=365, neighbour_days=30, now=_NOW)
    assert chiamate["eventi"] == (_NOW - timedelta(days=365), None)
    # Le allerte scorrono risk_assessments: un mese, non l'anno degli eventi.
    assert chiamate["allerte"] == (_NOW - timedelta(days=atlas.ALERT_DAYS), _NOW)
    # Il mancato di 90 giorni fa è fuori dalla retention: niente query dei vicini.
    assert chiamate["vicini"] == []


async def test_the_atlas_is_built_once_per_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    n = 0

    async def _load(*, days: int, neighbour_days: int, now: datetime | None = None) -> Any:
        nonlocal n
        n += 1
        return {"generated_at": _NOW, "days": days}

    monkeypatch.setattr(atlas, "load_atlas", _load)
    cache = _Cache()
    first = await atlas.cached_atlas(cache, days=30, neighbour_days=30)  # type: ignore[arg-type]  # finto DistributedCache
    second = await atlas.cached_atlas(cache, days=30, neighbour_days=30)  # type: ignore[arg-type]  # finto DistributedCache
    assert n == 1 and first == second
    # La prima visita riceve la stessa forma della cache: JSON, non oggetti.
    assert first["generated_at"] == str(_NOW)
    assert cache.ttl == atlas.CACHE_TTL_SECONDS
    assert set(cache.store) == {atlas.cache_key(30)}


def test_the_endpoint_is_public_read_only_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate: dict[str, Any] = {}
    _finte_letture(monkeypatch, chiamate)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    app.dependency_overrides[dependencies._get_settings] = lambda: Settings()
    c = TestClient(app)
    r = c.get("/api/events-atlas?days=365")
    assert r.status_code == 200
    body = r.json()
    assert [e["id"] for e in body["events"]] == ["nuovo", "vecchio"]
    assert body["events"][0]["lead"]["class"] == "High"
    assert body["alerts_without_event"][0]["municipality"] == "Abbadia Cerreto"
    assert c.get(f"/api/events-atlas?days={atlas.MAX_DAYS + 1}").status_code == 422
    assert c.post("/api/events-atlas").status_code == 405


def _effis_event() -> repo.EventRow:
    return _evento(
        "e4",
        "mancata",
        _misura("None", []),
        hazard=HazardType.WILDFIRE,
        fonti=({"ente": "EFFIS", "licenza": "Copernicus"},),
    )


def test_eo_evidence_only_for_events_with_a_satellite_source() -> None:
    """#830: la qualità EO si aggiunge ai soli eventi con una fonte satellitare;
    gli altri campi restano quelli di prima."""
    [senza] = _costruisci([_evento("e3", "mancata", _misura("None", []))], [])["events"]
    assert "eo_evidence" not in senza
    [con] = _costruisci([_effis_event()], [])["events"]
    eo = con.pop("eo_evidence")
    assert eo["sources"] == ["effis"] and eo["resolution_m"] == 250
    assert eo["quality_class"] in ("high", "medium", "low")
    assert set(con) == set(senza)


def test_the_endpoint_adds_eo_evidence_without_nulls_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chiamate: dict[str, Any] = {}
    _finte_letture(monkeypatch, chiamate)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    app.dependency_overrides[dependencies._get_settings] = lambda: Settings()
    c = TestClient(app)
    body = c.get("/api/events-atlas?days=365").json()
    # Nessuna fonte satellitare: la risposta non ha la chiave, nemmeno a null.
    assert all("eo_evidence" not in e for e in body["events"])
    assert set(body["events"][0]) == set(
        _costruisci([_evento("x", "mancata", {})], [])["events"][0]
    )

    async def _eventi(*, dal: datetime | None, al: datetime | None) -> list[repo.EventRow]:
        return [_effis_event()]

    monkeypatch.setattr(repo, "verified_events", _eventi)
    body = c.get("/api/events-atlas?days=30").json()
    assert body["events"][0]["eo_evidence"]["sources"] == ["effis"]
