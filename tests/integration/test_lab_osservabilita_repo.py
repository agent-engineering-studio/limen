"""Le letture della vista «stato» del laboratorio contro un PostgreSQL vero (#879)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_planner_sessions_repo as sessions
from limen.data.repos import lab_proposte_repo
from limen.lab_api import letture

pytestmark = pytest.mark.integration


def _nuova(nome: str, priorita: int = 0) -> repo.Nuova:
    return repo.Nuova(
        nome=nome,
        hazard="landslide",
        comando="backtest",
        parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
        issue=712,
        priorita=priorita,
        fingerprint=f"{nome}-fp",
    )


async def test_la_coda_ha_il_tentativo_le_risorse_e_l_impronta(
    reset_db: None, pg_pool: object
) -> None:
    corre = await repo.aggiungi(_nuova("corre"))
    await repo.aggiungi(_nuova("aspetta", priorita=5))
    fallisce = await repo.aggiungi(_nuova("fallisce"))
    finisce = await repo.aggiungi(_nuova("finisce"))

    for eid in (fallisce, finisce):
        assert await repo.prendi(eid, "lab:test", "/tmp/lab") is not None
    await repo.chiudi(fallisce, stato="fallito", errore="uscito con -9", risorse={"picco_gb": 2.9})
    await repo.chiudi(finisce, stato="finito", metriche={"x": 1})
    assert await repo.prendi(corre, "lab:test", "/tmp/lab") is not None
    await repo.set_attempt_fingerprint(corre, 1, "abc123", {"k": 1})
    await repo.picco_in_corso(corre, 1, 1.25)
    await repo.avanza(corre, {"ore_fatte": 10, "ore_totali": 40})

    righe = await repo.osservabilita(falliti_ore=24, limite=50)
    assert [r["nome"] for r in righe] == ["corre", "aspetta", "fallisce"]
    r = righe[0]
    assert r["t_fingerprint"] == "abc123" and r["fingerprint"] == "corre-fp"
    assert r["t_risorse"] == {"picco_gb": 1.25}
    assert r["avanzamento"] == {"ore_fatte": 10, "ore_totali": 40}
    assert righe[1]["t_numero"] is None
    assert righe[2]["t_risorse"] == {"picco_gb": 2.9}

    a = await repo.attivita()
    assert (a["in_corso"], a["in_coda"], a["falliti_24h"]) == (1, 1, 1)
    assert a["ultimo_battito"] is not None and a["ultima_fine"] is not None

    s = await letture.stato()
    assert s["health"]["state"] == "ok"
    assert [c["name"] for c in s["runs"]] == ["corre", "aspetta", "fallisce"]
    assert s["runs"][0]["progress"] == 0.25


async def test_il_planner_di_oggi_e_la_storia(reset_db: None, pg_pool: object) -> None:
    await sessions.record(
        hazard="landslide",
        proposer="model",
        model=None,
        outcome="skipped",
        errors=["circuit breaker aperto"],
    )
    inizio = datetime.now(UTC) - timedelta(minutes=1)
    [s] = await sessions.since(inizio)
    assert s["outcome"] == "skipped" and s["errors"] == ["circuit breaker aperto"]
    assert s["registered"] == 0 and s["enqueued"] == 0
    assert await sessions.since(datetime.now(UTC) + timedelta(minutes=1)) == []
    assert await lab_proposte_repo.dal(inizio) == []

    eid = await repo.aggiungi(_nuova("storia"))
    [e] = await letture.storia(issue=712)
    assert e["id"] == eid and e["fingerprint"] == "storia-fp"
    assert [x["id"] for x in await letture.storia(impronta="storia-f")] == [eid]
    assert await letture.storia(impronta="ffffff") == []
