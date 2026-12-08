"""Il laboratorio visto da fuori (#879): la forma di coda, salute e planner, e le route."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from limen.core import lab_broker
from limen.core import lab_osservabilita as oss
from limen.data.repos import esperimenti_repo, lab_planner_sessions_repo, lab_proposte_repo
from limen.data.repos.lab_proposte_repo import Proposta
from limen.lab_api import letture
from limen.lab_api.rest import router

ADESSO = datetime(2026, 12, 8, 10, tzinfo=UTC)
ORA = timedelta(hours=1)


def _riga(**over: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "id": 7,
        "nome": "C9 Liguria",
        "issue": 712,
        "hazard_type": "landslide",
        "comando": "backtest",
        "stato": "in_corso",
        "priorita": 0,
        "tentativo": 2,
        "runner": "lab:1",
        "creato_at": ADESSO - 5 * ORA,
        "in_coda_da": ADESSO - 4 * ORA,
        "iniziato_at": ADESSO - 2 * ORA,
        "finito_at": None,
        "battito_at": ADESSO - timedelta(seconds=20),
        "avanzamento": {"ore_fatte": 30, "ore_totali": 120, "fase": "replay"},
        "errore": None,
        "dipende_da": [],
        "fingerprint": "aaaa",
        "identita": "id1",
        "t_numero": 2,
        "t_stato": "in_corso",
        "t_risorse": {"picco_gb": 1.7},
        "t_fingerprint": "bbbb",
        "t_iniziato_at": ADESSO - 2 * ORA,
        "t_finito_at": None,
        "t_codice_uscita": None,
    }
    r.update(over)
    return r


def _corsa(**over: Any) -> dict[str, Any]:
    return oss.corsa(_riga(**over), adesso=ADESSO, durata_massima_ore=24, lease_secondi=300)


def test_una_corsa_in_corso_ha_avanzamento_durata_risorse_e_l_impronta_del_tentativo() -> None:
    c = _corsa()
    assert c["progress"] == 0.25
    assert c["stage"] == "replay"
    assert c["duration_s"] == 7200
    assert c["heartbeat_age_s"] == 20
    assert c["attempt"] == 2
    assert c["resources"] == {"picco_gb": 1.7}
    assert c["fingerprint"] == "bbbb"
    assert not c["over_timeout"] and not c["stale_heartbeat"]


def test_in_coda_aspetta_e_non_ha_durata_ne_avanzamento_inventati() -> None:
    c = _corsa(
        stato="in_coda",
        iniziato_at=None,
        battito_at=None,
        avanzamento=None,
        t_fingerprint=None,
        t_risorse=None,
    )
    assert c["waiting_s"] == 4 * 3600
    assert c["duration_s"] is None
    assert c["progress"] is None
    assert c["resources"] is None
    assert c["fingerprint"] == "aaaa"
    assert not c["stale_heartbeat"]


def test_una_corsa_oltre_il_tempo_o_senza_battito_e_un_allarme() -> None:
    lunga = _corsa(iniziato_at=ADESSO - 25 * ORA)
    ferma = _corsa(id=8, battito_at=ADESSO - timedelta(minutes=10))
    assert lunga["over_timeout"] and ferma["stale_heartbeat"]
    s = oss.salute(
        {"ultimo_battito": ADESSO - ORA, "in_corso": 2, "in_coda": 0},
        [lunga, ferma],
        adesso=ADESSO,
        lease_secondi=300,
        durata_massima_ore=24,
    )
    assert s["state"] == "alert"
    assert [(a["code"], a["run"]) for a in s["alerts"]] == [
        ("over_timeout", 7),
        ("stale_heartbeat", 8),
    ]


def test_la_coda_ferma_e_un_allarme_la_coda_vuota_no() -> None:
    base = {"ultima_fine": ADESSO - 3 * ORA, "in_corso": 0}
    ferma = oss.salute(
        {**base, "in_coda": 2}, [], adesso=ADESSO, lease_secondi=300, durata_massima_ore=24
    )
    assert ferma["alerts"] == [
        {"code": "queue_idle", "queued": 2, "seconds": 3 * 3600, "limit_s": 300}
    ]
    vuota = oss.salute(
        {**base, "in_coda": 0}, [], adesso=ADESSO, lease_secondi=300, durata_massima_ore=24
    )
    assert vuota["state"] == "ok" and vuota["alerts"] == []
    assert vuota["last_activity_at"] == (ADESSO - 3 * ORA).isoformat()


def test_mai_corso_e_sconosciuto_non_ok() -> None:
    s = oss.salute({}, [], adesso=ADESSO, lease_secondi=300, durata_massima_ore=24)
    assert s["state"] == "unknown"
    assert s["last_activity_at"] is None and s["idle_s"] is None


def _proposta(**over: Any) -> Proposta:
    base: dict[str, Any] = {
        "id": 3,
        "hazard": "landslide",
        "comando": "backtest",
        "parametri": {},
        "identita": "x",
        "nome": "planner · nodi 0,2",
        "ipotesi": {"id": "h1", "statement": "S" * 500, "falsified_if": "…"},
        "prove": ("esperimento:35",),
        "spazio_sha256": "s",
        "modello": "qwen",
        "stato": "rifiutata",
        "motivi": ["finestra nel periodo sigillato"],
        "esperimento_id": None,
        "deciso_da": "broker",
        "deciso_at": ADESSO,
        "creata_at": ADESSO,
    }
    base.update(over)
    return Proposta(**base)


def test_il_planner_di_oggi_contro_i_tetti_e_perche_si_e_fermato() -> None:
    p = lab_broker.policy()
    out = oss.planner(
        p,
        oggi_model=(p.max_proposals_per_day + 2, 1),
        oggi_baseline=(1, 0),
        sessioni=[
            {
                "id": 1,
                "hazard": "landslide",
                "proposer": "model",
                "model": None,
                "outcome": "skipped",
                "errors": ["circuit breaker aperto"],
                "requests": 0,
                "registered": 0,
                "enqueued": 0,
                "rejected": 1,
                "duplicates": 0,
                "over_cap": 2,
                "recorded_at": ADESSO,
            }
        ],
        proposte=[_proposta(), _proposta(id=4, modello="baseline", stato="proposta")],
        enqueue_auto=False,
        adesso=ADESSO,
    )
    assert out["day"] == "2026-12-08"
    assert out["mode"] == "propose_only"
    assert out["budget"]["model"]["proposals_left"] == 0
    assert out["budget"]["model"]["enqueue_left"] == p.max_enqueued_per_day - 1
    assert out["budget"]["baseline"]["proposed"] == 1
    assert out["sessions"][0]["reasons"] == [
        "circuit breaker aperto",
        "over_cap:2",
        "rejected:1",
    ]
    rif, base = out["proposals"]
    assert rif["reasons"] == ["finestra nel periodo sigillato"]
    assert rif["evidence"] == ["esperimento:35"]
    assert len(rif["hypothesis"]) == 300
    assert base["proposer"] == "baseline"


def test_il_giorno_e_utc() -> None:
    sera = datetime(2026, 12, 8, 0, 30, tzinfo=UTC) - timedelta(hours=1)
    assert oss.inizio_giorno(sera) == datetime(2026, 12, 7, tzinfo=UTC)


@pytest.fixture
def repo_finti(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    chiamate: list[tuple[str, Any]] = []

    async def osservabilita(*, falliti_ore: float, limite: int) -> list[dict[str, Any]]:
        chiamate.append(("osservabilita", (falliti_ore, limite)))
        return [_riga(iniziato_at=ADESSO - 30 * ORA)]

    async def attivita() -> dict[str, Any]:
        return {"ultimo_battito": ADESSO, "in_corso": 1, "in_coda": 0, "falliti_24h": 3}

    async def oggi(*, baseline: bool = False) -> tuple[int, int]:
        return (0, 0) if baseline else (4, 1)

    async def since(start: datetime) -> list[dict[str, Any]]:
        chiamate.append(("since", start))
        return []

    async def dal(start: datetime) -> list[Proposta]:
        return [_proposta()]

    async def history(*, issue: int | None = None, key: str | None = None) -> list[Any]:
        chiamate.append(("history", (issue, key)))
        return [{"id": 1, "decision": "NO-GO", "decision_note": "carico alto", "attempts": []}]

    async def control() -> dict[str, Any]:
        return {"paused": False, "changed_at": None, "changed_by": None}

    from limen.core import lab_control

    monkeypatch.setattr(lab_control, "state", control)
    monkeypatch.setattr(esperimenti_repo, "osservabilita", osservabilita)
    monkeypatch.setattr(esperimenti_repo, "attivita", attivita)
    monkeypatch.setattr(esperimenti_repo, "history", history)
    monkeypatch.setattr(lab_proposte_repo, "oggi", oggi)
    monkeypatch.setattr(lab_proposte_repo, "dal", dal)
    monkeypatch.setattr(lab_planner_sessions_repo, "since", since)
    return chiamate


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


async def test_lo_stato_mette_insieme_coda_salute_e_planner(
    repo_finti: list[tuple[str, Any]],
) -> None:
    s = await letture.stato(ADESSO)
    assert s["generated_at"] == ADESSO.isoformat()
    [c] = s["runs"]
    assert c["over_timeout"]
    assert s["health"]["state"] == "alert"
    assert s["health"]["failed_24h"] == 3
    assert s["planner"]["budget"]["model"]["proposed"] == 4
    assert ("osservabilita", (letture.FALLITI_ORE, letture.CODA_MAX)) in repo_finti
    assert ("since", datetime(2026, 12, 8, tzinfo=UTC)) in repo_finti


@pytest.mark.usefixtures("repo_finti")
def test_la_route_dello_stato_non_si_mette_in_cache_e_non_si_scrive() -> None:
    c = _client()
    r = c.get("/api/lab/stato")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
    assert set(r.json()) == {"generated_at", "control", "health", "runs", "planner"}
    assert c.post("/api/lab/stato").status_code == 405


def test_la_storia_vuole_un_issue_o_un_impronta(repo_finti: list[tuple[str, Any]]) -> None:
    c = _client()
    r = c.get("/api/lab/storia?issue=712")
    assert r.status_code == 200
    assert r.json()["esperimenti"][0]["decision"] == "NO-GO"
    assert c.get("/api/lab/storia?impronta=ABCDEF12").status_code == 200
    assert ("history", (712, None)) in repo_finti
    assert ("history", (None, "ABCDEF12")) in repo_finti
    assert c.get("/api/lab/storia").status_code == 422
    assert c.get("/api/lab/storia?issue=1&impronta=abcdef").status_code == 422
    assert c.get("/api/lab/storia?impronta=abc").status_code == 422
    assert c.get("/api/lab/storia?impronta=zzzzzzz").status_code == 422
