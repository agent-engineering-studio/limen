"""L'Osservatorio scientifico (#834): la forma del tabellone, la cache, la rotta."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.api import dependencies
from limen.api.endpoints import observatory as ep
from limen.config.settings import ScoringEngineKind, ScoringMode, ScoringSettings, Settings
from limen.core import observatory
from limen.core.models.hazard import HazardType
from limen.data.repos.esperimenti_repo import Esperimento
from limen.data.repos.verifiche_eventi_repo import RigaVerifica

_NOW = datetime(2026, 12, 8, 10, tzinfo=UTC)


def _riga(
    slug: str, esito: str, *, moderato: int | None, fondo: str | None, sopra: int | None
) -> RigaVerifica:
    return RigaVerifica(
        slug=slug,
        hazard=HazardType.LANDSLIDE,
        esito=esito,
        evento_at=datetime(2026, 11, int(slug[-1]) + 1, tzinfo=UTC),
        luogo="X",
        anticipo_ore_moderato=moderato,
        anticipo_ore_alto=None,
        classe_prevista_max=None,
        fondo_classe_max=fondo,
        fondo_giorni_moderato=None,
        anticipo_sopra_fondo_ore=sopra,
    )


_RIGHE = [
    _riga("e1", "anticipata", moderato=30, fondo="Low", sopra=20),
    _riga("e2", "mancata", moderato=None, fondo="Low", sopra=None),
    _riga("e3", "contemporanea", moderato=40, fondo="Moderate", sopra=None),
    _riga("e4", "anticipata", moderato=50, fondo="Low", sopra=40),
    _riga("e5", "non_verificabile", moderato=None, fondo=None, sopra=None),
]


def _esperimento(id_: int, comando: str, metriche: dict[str, Any] | None, **kw: Any) -> Esperimento:
    base = Esperimento(
        id=id_,
        nome=f"corsa {id_}",
        descrizione="",
        hazard_type="landslide",
        comando=comando,
        parametri={},
        argomenti=[],
        issue=712,
        stato="finito",
        priorita=0,
        creato_at=_NOW,
        iniziato_at=_NOW,
        finito_at=_NOW.replace(day=id_),
        avanzamento=None,
        metriche=metriche,
        provenienza={"commit": "abc1234def"},
        errore=None,
        decisione=None,
        decisione_nota=None,
        decisione_at=None,
    )
    return replace(base, **kw)


def _lettura(colti: int, verificabili: int, carico: float) -> dict[str, Any]:
    return {
        "soglia": 0.42,
        "eventi": verificabili + 1,
        "verificabili": verificabili,
        "colti": colti,
        "colti_certi": colti - 1,
        "verificabili_con_anticipo": verificabili - 1,
        "recall": colti / verificabili,
        "carico": carico,
        "far": 0.8,
        "precisione": 0.2,
        "pr_auc": 0.31,
        "comuni_giorno": 1000,
        "colti_con_anticipo": {"1": colti - 1, "2": 2},
    }


_BENCHMARK = {
    "pericolo": "landslide",
    "manifest": "benchmark_landslide_abc.manifest.json",
    "champion": "v1",
    "giorni_calibrazione": ["2024-01-01", "2024-12-31", 366],
    "giorni_prova": ["2025-01-01", "2025-06-30", 181],
    "motori": {
        "v1": {
            "a_carico": _lettura(8, 10, 0.1),
            "recall_a_carico": {"stima": 0.8, "basso": 0.6, "alto": 0.95},
            "recall_certa_a_carico": {"stima": 0.77, "basso": 0.5, "alto": 0.9},
            "pubblica": _lettura(9, 10, 0.2),
            "recall_pubblica": {"stima": 0.9, "basso": None, "alto": None},
        },
        "ml": {
            "a_carico": _lettura(7, 10, 0.1),
            "recall_a_carico": {"stima": 0.7, "basso": 0.5, "alto": 0.9},
            "recall_certa_a_carico": {"stima": 0.66, "basso": 0.4, "alto": 0.8},
            "pubblica": None,
        },
    },
    "confronti": {
        "ml": {"differenza": {"stima": -0.1, "basso": -0.3, "alto": 0.1}, "non_regredisce": False}
    },
    "gate": {"ml": {"outcome": "NO_GO", "checks": {}, "reasons": ["improvement"]}},
}

_BACKTEST_FRANE = {
    "aoi": "it-liguria",
    "inizio": "2019-11-01T00:00:00+00:00",
    "fine": "2019-11-30T00:00:00+00:00",
    "per_cella": {
        "eventi": 20,
        "colti": 12,
        "hit_rate": 0.6,
        "far": 0.9,
        "anticipo_medio_ore": 18.0,
        "quota_celle_in_allerta": 0.15,
    },
}

_BACKTEST_INCENDI = {
    "aoi": "it-basilicata",
    "inizio": "2025-06-01",
    "fine": "2025-09-30",
    "per_cella": {
        "incendi": 14,
        "colti": 11,
        "hit_rate": 11 / 14,
        "far": None,
        "base_rate": 0.43,
        "anticipo_medio_ore": 30.0,
        "carico_celle": 0.0,
    },
}


def _build(righe: list[RigaVerifica], esperimenti: list[Esperimento]) -> dict[str, Any]:
    return observatory.build(righe, esperimenti, engine="deterministic", mode="shadow", now=_NOW)


def _hazard(report: dict[str, Any], h: str) -> dict[str, Any]:
    return next(x for x in report["hazards"] if x["hazard"] == h)


def test_live_hit_rate_carries_its_base_rate_and_denominator() -> None:
    live = _hazard(_build(_RIGHE, []), "landslide")["live"]
    # Quattro verificate (la non verificabile è fuori dal denominatore).
    assert live["events"] == 4 and live["unverifiable"] == 1
    assert live["hit_rate"] == {"value": 0.75, "numerator": 3, "denominator": 4}
    assert live["base_rate"] == {
        "value": 0.25,
        "numerator": 1,
        "denominator": 4,
        "definition": "background_moderate",
    }
    assert live["lift"] == pytest.approx(3.0)
    assert live["lead_time"] == {"kind": "median_hours", "value": 30.0, "n": 2}
    assert live["period"]["from"].startswith("2026-11-02")
    assert live["period"]["to"].startswith("2026-11-06")


def test_what_the_source_does_not_give_is_none_not_zero() -> None:
    live = _hazard(_build(_RIGHE, []), "landslide")["live"]
    assert live["far"] is None and live["alert_load"] is None and live["interval"] is None
    report = _build(_RIGHE, [])
    assert _hazard(report, "flood") == {
        "hazard": "flood",
        "live": None,
        "benchmark": None,
        "backtest": None,
    }


def test_benchmark_keeps_the_bootstrap_intervals_and_the_gate() -> None:
    b = _hazard(_build([], [_esperimento(3, "benchmark", _BENCHMARK)]), "landslide")["benchmark"]
    assert b["champion"] == "v1"
    assert b["test_period"] == {"from": "2025-01-01", "to": "2025-06-30", "days": 181}
    v1, ml = b["engines"]
    assert (v1["role"], ml["role"]) == ("champion", "challenger")
    assert v1["interval_hit_rate_lead"] == {"estimate": 0.77, "low": 0.5, "high": 0.9}
    # Un intervallo senza estremi non è un intervallo.
    assert v1["interval_public_hit_rate"] is None
    lettura = v1["at_fixed_load"]
    assert lettura["hit_rate"] == {"value": 0.8, "numerator": 8, "denominator": 10}
    assert lettura["base_rate"]["definition"] == "alert_load"
    assert lettura["base_rate"]["value"] == 0.1 and lettura["alert_load"]["denominator"] == 1000
    assert lettura["lift"] == pytest.approx(8.0)
    assert lettura["lead_time"]["days"] == {"1": 7, "2": 2}
    assert ml["gate"] == {"outcome": "NO_GO", "reasons": ["improvement"]}
    assert ml["non_regression"] is False and ml["at_public_thresholds"] is None


def test_an_old_benchmark_without_periods_says_so() -> None:
    vecchio = {k: v for k, v in _BENCHMARK.items() if k not in ("champion", "giorni_prova")}
    b = _hazard(_build([], [_esperimento(3, "benchmark", vecchio)]), "landslide")["benchmark"]
    # Senza `champion` scritto è l'unico motore senza gate.
    assert b["champion"] == "v1" and b["test_period"] is None


def test_the_latest_finished_run_wins_and_unfinished_ones_are_ignored() -> None:
    esperimenti = [
        _esperimento(2, "benchmark", _BENCHMARK),
        _esperimento(5, "benchmark", _BENCHMARK),
        _esperimento(7, "benchmark", None, stato="in_corso", finito_at=None),
    ]
    b = _hazard(_build([], esperimenti), "landslide")["benchmark"]
    assert b["experiment_id"] == 5


def test_landslide_backtest_reads_the_alert_load_as_base_rate() -> None:
    t = _hazard(_build([], [_esperimento(4, "backtest", _BACKTEST_FRANE)]), "landslide")["backtest"]
    assert t["hit_rate"] == {"value": 0.6, "numerator": 12, "denominator": 20}
    assert t["base_rate"]["definition"] == "alert_load" and t["base_rate"]["value"] == 0.15
    assert t["lift"] == pytest.approx(4.0)
    assert t["period"] == {"from": _BACKTEST_FRANE["inizio"], "to": _BACKTEST_FRANE["fine"]}
    assert t["lead_time"] == {"kind": "mean_hours", "value": 18.0}


def test_wildfire_backtest_uses_its_season_base_rate() -> None:
    e = _esperimento(4, "backtest-wildfire", _BACKTEST_INCENDI, hazard_type=None)
    t = _hazard(_build([], [e]), "wildfire")["backtest"]
    assert t["base_rate"]["definition"] == "season_base_rate"
    assert t["base_rate"]["value"] == 0.43 and t["events"] == 14
    assert t["far"]["value"] is None


def test_flood_backtest_reads_the_first_measurable_mode() -> None:
    metriche = {
        "aoi": "it-emilia-romagna",
        "inizio": "2023-04-18",
        "fine": "2024-10-23",
        "per_modalita": {
            "vuota": {"misurabile": False, "hit_rate": None},
            "pioggia": {
                "misurabile": True,
                "celle_vere": 50,
                "colti": 20,
                "hit_rate": 0.4,
                "far": 0.5,
                "base_rate": 0.1,
                "anticipo_medio_ore": None,
            },
        },
    }
    e = _esperimento(4, "backtest-flood", metriche, hazard_type="flood")
    t = _hazard(_build([], [e]), "flood")["backtest"]
    assert t["hit_rate"] == {"value": 0.4, "numerator": 20, "denominator": 50}
    assert t["lead_time"]["value"] is None


def test_register_has_metric_decision_and_report_link() -> None:
    esperimenti = [
        _esperimento(
            3, "benchmark", _BENCHMARK, decisione="NO-GO", decisione_nota="campione piccolo"
        ),
        _esperimento(4, "backtest", _BACKTEST_FRANE),
        _esperimento(6, "misura", {"auc": 0.6}),
        _esperimento(8, "backtest", None, stato="in_coda", finito_at=None),
    ]
    reg = {e["id"]: e for e in _build([], esperimenti)["experiments"]}
    assert reg[3]["metric"] == {"key": "hit_rate_lead_at_fixed_load", "value": 0.77}
    assert (reg[3]["decision"], reg[3]["decision_note"]) == ("NO-GO", "campione piccolo")
    assert reg[3]["report_url"] == "/api/lab/esperimenti/3/report"
    assert reg[3]["commit"] == "abc1234def"
    assert reg[4]["metric"] == {"key": "hit_rate", "value": 0.6}
    assert reg[6]["metric"] is None
    assert reg[8]["metric"] is None and reg[8]["report_url"] is None


def test_promotion_is_never_implied() -> None:
    report = _build([], [_esperimento(3, "benchmark", _BENCHMARK)])
    assert report["champion"] == {
        "engine": "deterministic",
        "mode": "shadow",
        "promotion": "operator",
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


def _finte_letture(monkeypatch: pytest.MonkeyPatch, *, rotto: bool = False) -> list[int]:
    chiamate: list[int] = []

    async def _elenca() -> list[RigaVerifica]:
        chiamate.append(1)
        if rotto:
            raise RuntimeError("db giù")
        return _RIGHE

    async def _lista(limite: int, scarto: int) -> list[Esperimento]:
        return [_esperimento(3, "benchmark", _BENCHMARK)]

    monkeypatch.setattr(observatory, "elenca_corrette", _elenca)
    monkeypatch.setattr(observatory.esperimenti_repo, "lista", _lista)
    return chiamate


async def test_the_scoreboard_is_read_once_per_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate = _finte_letture(monkeypatch)
    cache = _Cache()
    first = await observatory.cached(cache, engine="deterministic", mode="champion_only")  # type: ignore[arg-type]  # finto DistributedCache
    second = await observatory.cached(cache, engine="deterministic", mode="champion_only")  # type: ignore[arg-type]  # finto DistributedCache
    assert len(chiamate) == 1 and first == second
    assert cache.ttl == observatory.CACHE_TTL_SECONDS


async def test_a_degraded_read_is_said_and_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    chiamate = _finte_letture(monkeypatch, rotto=True)
    cache = _Cache()
    report = await observatory.cached(cache, engine="deterministic", mode="champion_only")  # type: ignore[arg-type]  # finto DistributedCache
    await observatory.cached(cache, engine="deterministic", mode="champion_only")  # type: ignore[arg-type]  # finto DistributedCache
    assert report["degraded"] == ["verifiche"]
    assert _hazard(report, "landslide")["benchmark"] is not None
    assert len(chiamate) == 2 and cache.store == {}


def test_the_endpoint_is_public_and_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    _finte_letture(monkeypatch)
    app = FastAPI()
    app.include_router(ep.router)
    app.dependency_overrides[dependencies._get_cache] = _Cache
    # Il motore dagli argomenti, non da un `.env` della macchina che prova.
    scoring = ScoringSettings(engine=ScoringEngineKind.ML, mode=ScoringMode.SHADOW)
    app.dependency_overrides[dependencies._get_settings] = lambda: Settings(scoring=scoring)
    c = TestClient(app)
    r = c.get("/api/observatory")
    assert r.status_code == 200
    body = r.json()
    assert body["champion"] == {"engine": "ml", "mode": "shadow", "promotion": "operator"}
    assert {h["hazard"] for h in body["hazards"]} == {h.value for h in HazardType}
    assert c.post("/api/observatory").status_code == 405
