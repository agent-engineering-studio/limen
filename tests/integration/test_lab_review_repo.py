"""La revisione scientifica contro un PostgreSQL vero (#877, migrazione 120)."""

from __future__ import annotations

from datetime import date

import pytest

from limen.cli import lab_review as cli
from limen.core.lab import ExposureWindow
from limen.data.repos import esperimenti_repo as repo
from limen.data.repos import lab_holdout_repo as holdout

pytestmark = pytest.mark.integration

_RUNNER = "lab:1:prova"
_IMPRONTA = "ef" * 32
_METRICHE = {
    "per_cella": {"hit_rate": 0.8, "quota_celle_in_allerta": 0.05, "eventi": 10},
    "per_comune": {
        "eventi": 10,
        "colti_carico": 5,
        "carico_effettivo": 0.12,
        "obiettivo": 0.9,
        "carico_massimo": 0.1,
    },
}


async def _finita() -> int:
    eid = await repo.aggiungi(
        repo.Nuova(
            nome="revisione",
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
            fingerprint=_IMPRONTA,
            fingerprint_inputs={"schema": 1},
        )
    )
    assert await repo.prendi_prossimo(_RUNNER, "/lab") is not None
    await repo.set_attempt_fingerprint(
        eid,
        1,
        _IMPRONTA,
        {"code": {"commit": "abc"}, "data": {"catalogue": "c1", "dataset_versions": {}}},
    )
    await holdout.register_exposure(
        eid,
        1,
        "backtest",
        "landslide",
        "it-liguria",
        ExposureWindow(date(2020, 1, 1), date(2020, 12, 31), tuning=True),
    )
    await repo.chiudi(eid, stato="finito", metriche=_METRICHE, commit_sha="abc")
    return eid


async def test_la_revisione_legge_tentativo_ed_esposizioni_e_la_storia_la_mostra(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _finita()
    material = await repo.review_material(eid)
    assert material is not None
    assert (material.attempt, material.attempt_commit) == (1, "abc")
    assert [e.holdout_id for e in material.exposures] == [None]
    assert await repo.experiment_by_fingerprint(_IMPRONTA[:10]) == eid

    doc = await cli.build(eid)
    assert doc is not None
    stati = {i["id"]: i["status"] for i in doc["items"]}
    assert stati["sealed_period"] == "pass" and stati["provenance"] == "pass"
    [storia] = await repo.history(key=_IMPRONTA[:12])
    assert storia["review"]["verdict"] == doc["verdict"]


async def test_decidi_si_ferma_sulle_voci_bloccanti_salvo_force(
    reset_db: None, pg_pool: object
) -> None:
    eid = await _finita()
    # GO con il gate per comune non superato (colti 50 %, carico 12 %).
    assert (await cli.decide_esito(eid, "GO", "provo", force=False)).code == 4
    e = await repo.dettaglio(eid)
    assert e is not None and e.decisione is None
    assert (await cli.decide_esito(eid, "NO-GO", "gate non superato", force=False)).code == 0
    e = await repo.dettaglio(eid)
    assert e is not None and e.decisione == "NO-GO"
    assert (await cli.decide_esito(eid, "GO", "lo voglio", force=True)).code == 0
    [storia] = await repo.history(key=_IMPRONTA[:12])
    assert storia["decision"] == "GO"
    assert storia["review"]["blocking_failures"] == ["decision_consistency"]


async def test_un_esperimento_non_finito_non_si_rivede(reset_db: None, pg_pool: object) -> None:
    eid = await repo.aggiungi(
        repo.Nuova(
            nome="in coda",
            hazard="landslide",
            comando="backtest",
            parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
        )
    )
    with pytest.raises(Exception, match="non finito"):
        await cli.build(eid)
    assert not await repo.save_review(eid, {"verdict": "ok"})
    assert (await cli.decide_esito(eid, "GO", "", force=True)).code == 1
