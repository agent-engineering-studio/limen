"""Le query della dashboard ``#/lab`` contro un PostgreSQL vero.

Territori dalle verifiche, modello e token da ``spesa_llm``, la striscia e i
conti delle corse, l'ultimo sfidante sulla tabella partizionata, sessioni del
planner e proposte. ``reset_db`` non svuota ``spesa_llm``: le righe di questi
test hanno un'origine loro e si cancellano alla fine.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from shapely.geometry import Point

from limen.cli.seed import run as run_seed
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import (
    esperimenti_repo,
    lab_planner_sessions_repo,
    lab_proposte_repo,
    model_runs_repo,
    partitions_repo,
    spesa_llm_repo,
    verifiche_eventi_repo,
)
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

#: L'origine delle righe di `spesa_llm` scritte qui, per ripulirle.
_ORIGINE = "test-lab-dashboard"


@pytest.fixture
async def spesa_pulita(pg_pool: object) -> AsyncIterator[None]:
    async def _via() -> None:
        async with acquire() as conn:
            await conn.execute("DELETE FROM spesa_llm WHERE origine LIKE $1", f"{_ORIGINE}%")

    await _via()
    yield
    await _via()


def _verifica(slug: str, punto: Point, esito: str) -> verifiche_eventi_repo.VerificaEvento:
    return verifiche_eventi_repo.VerificaEvento(
        slug=slug,
        hazard=HazardType.LANDSLIDE,
        esito=esito,
        evento_at=datetime(2026, 11, 2, 12, tzinfo=UTC),
        precisione_ora="T2",
        luogo=slug,
        # Il punto vince sul centroide dei comuni; la colonna vuole almeno un codice.
        comuni=("007003",),
        misura={"fondo_classe_max": "Moderate"},
        punto=punto,
        precisione_luogo="P1",
    )


async def _centro_aoi(aoi_id: str) -> Point:
    async with acquire() as conn:
        r = await conn.fetchrow(
            "SELECT ST_X(c) AS lon, ST_Y(c) AS lat"
            " FROM (SELECT ST_PointOnSurface(geom) AS c FROM aoi WHERE id = $1) s",
            aoi_id,
        )
    assert r is not None
    return Point(float(r["lon"]), float(r["lat"]))


async def test_per_territorio_counts_only_events_inside_the_region(
    reset_db: None, pg_pool: object
) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    dentro = await _centro_aoi(SEED_SMALL_AOI)
    await verifiche_eventi_repo.upsert(_verifica("dentro", dentro, "anticipata"))
    # Il Salento: fuori dall'unica regione seminata.
    await verifiche_eventi_repo.upsert(_verifica("fuori", Point(18.2, 40.1), "mancata"))

    regioni = await verifiche_eventi_repo.regioni()
    assert SEED_SMALL_AOI in {r for r, _ in regioni}

    righe = await verifiche_eventi_repo.per_territorio(HazardType.LANDSLIDE)
    per_aoi = {r.esito: r.aoi_id for r in righe}
    assert per_aoi == {"anticipata": SEED_SMALL_AOI, "mancata": None}
    nella_regione = [r for r in righe if r.aoi_id == SEED_SMALL_AOI]
    assert len(nella_regione) == 1
    assert nella_regione[0].fondo_classe_max == "Moderate"
    # Una misura senza `evento` non ha l'anticipo calcolato: None, non zero.
    assert nella_regione[0].anticipo_sopra_fondo_ore is None

    # Un pericolo senza verifiche non dà righe a zero: non dà righe.
    assert await verifiche_eventi_repo.per_territorio(HazardType.WILDFIRE) == []


async def test_ultimo_modello_and_daily_tokens(spesa_pulita: None) -> None:
    for modello, tin, tout in (("modello-a", 100, 20), ("modello-b", 300, 40)):
        await spesa_llm_repo.registra(
            origine=f"{_ORIGINE}-Planner",
            riferimento=None,
            modello=modello,
            input_tokens=tin,
            output_tokens=tout,
            costo_usd=Decimal("0.01"),
        )
    await spesa_llm_repo.registra(
        origine=f"{_ORIGINE}-Briefing",
        riferimento=None,
        modello="modello-c",
        input_tokens=50,
        output_tokens=5,
        costo_usd=Decimal("0.01"),
    )
    adesso = datetime.now(UTC)
    async with acquire() as conn:
        # La prima chiamata è di ieri: fuori dalla finestra di oggi.
        await conn.execute(
            "UPDATE spesa_llm SET registrata_at = now() - interval '1 day'"
            " WHERE origine = $1 AND modello = 'modello-a'",
            f"{_ORIGINE}-Planner",
        )

    finestra = (adesso - timedelta(hours=1), adesso + timedelta(minutes=1))
    assert await spesa_llm_repo.ultimo_modello([f"{_ORIGINE}-Planner"], *finestra) == "modello-b"
    assert (
        await spesa_llm_repo.ultimo_modello(
            [f"{_ORIGINE}-Planner"], adesso - timedelta(days=2), adesso - timedelta(hours=12)
        )
        == "modello-a"
    )
    assert await spesa_llm_repo.ultimo_modello([f"{_ORIGINE}-nessuno"], *finestra) is None

    righe = [r for r in await spesa_llm_repo.token_giornalieri(30) if r[1].startswith(_ORIGINE)]
    oggi = adesso.date()
    ieri = (adesso - timedelta(days=1)).date()
    assert (oggi, f"{_ORIGINE}-Planner", 340) in righe
    assert (ieri, f"{_ORIGINE}-Planner", 120) in righe
    assert (oggi, f"{_ORIGINE}-Briefing", 55) in righe
    assert all(isinstance(t, int) for _, _, t in righe)


def _nuova(nome: str) -> esperimenti_repo.Nuova:
    return esperimenti_repo.Nuova(
        nome=nome,
        hazard="landslide",
        comando="backtest",
        parametri={"LIMEN_BACKTEST_AOI": "it-liguria"},
        issue=712,
    )


async def test_timeline_and_counts(reset_db: None, pg_pool: object) -> None:
    recente = await esperimenti_repo.aggiungi(_nuova("recente"))
    vecchia = await esperimenti_repo.aggiungi(_nuova("vecchia"))
    in_coda = await esperimenti_repo.aggiungi(_nuova("in-coda"))
    for eid in (recente, vecchia):
        assert await esperimenti_repo.prendi(eid, "lab:test", "/tmp/lab") is not None
        await esperimenti_repo.chiudi(eid, stato="finito", metriche={"x": 1})
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET creato_at = now() - interval '70 days',"
            " iniziato_at = now() - interval '70 days', finito_at = now() - interval '60 days'"
            " WHERE id = $1",
            vecchia,
        )

    righe = await esperimenti_repo.timeline(30)
    assert {r["id"] for r in righe} == {recente, in_coda}
    per_id = {r["id"]: r for r in righe}
    assert per_id[in_coda]["stato"] == "in_coda" and per_id[in_coda]["finito_at"] is None
    assert per_id[recente]["stato"] == "finito" and per_id[recente]["iniziato_at"] is not None
    assert per_id[recente]["hazard_type"] == "landslide"
    assert len(await esperimenti_repo.timeline(90)) == 3

    # Settanta giorni fa è sempre un altro mese UTC.
    assert await esperimenti_repo.conti() == {"total": 3, "month": 2}


async def test_latest_challenger_on_the_partitioned_table(reset_db: None, pg_pool: object) -> None:
    await run_seed(only=[SEED_SMALL_AOI])
    await partitions_repo.ensure()
    async with acquire() as conn:
        cella = await conn.fetchval(
            "SELECT id FROM grid_cells WHERE aoi_id = $1 ORDER BY id LIMIT 1", SEED_SMALL_AOI
        )
    adesso = datetime.now(UTC)
    since = adesso - timedelta(days=14)
    assert await model_runs_repo.latest_challenger(HazardType.LANDSLIDE, since=since) is None

    def _riga(versione: str, ruolo: model_runs_repo.ModelRole) -> model_runs_repo.ModelRunRow:
        return model_runs_repo.ModelRunRow(
            cell_id=cella,
            valuation_time=adesso,
            aoi_id=SEED_SMALL_AOI,
            model_uri=f"models:/limen-landslide-ml/{versione}-{ruolo}",
            model_version=versione,
            role=ruolo,
            probability=0.3,
            risk_class="Low",
            breakdown={},
        )

    await model_runs_repo.insert_many([_riga("7", "challenger"), _riga("1", "champion")])
    ultimo = await model_runs_repo.latest_challenger(HazardType.LANDSLIDE, since=since)
    assert ultimo is not None and ultimo[0] == "7"
    assert ultimo[1] >= since
    # Altro pericolo, o una finestra che comincia dopo: niente.
    assert await model_runs_repo.latest_challenger(HazardType.FLOOD, since=since) is None
    assert (
        await model_runs_repo.latest_challenger(
            HazardType.LANDSLIDE, since=adesso + timedelta(hours=1)
        )
        is None
    )


async def test_recent_sessions_and_proposal_count(reset_db: None, pg_pool: object) -> None:
    assert await lab_planner_sessions_repo.recent(5) == []
    assert await lab_proposte_repo.conta() == 0
    for esito in ("ok", "call_error", "skipped"):
        await lab_planner_sessions_repo.record(
            hazard="flood",
            proposer="model",
            model="chat",
            outcome=esito,
            errors=["TimeoutError: il gateway"] if esito == "call_error" else [],
            registered=[1, 2] if esito == "ok" else [],
            rejected=1,
        )
    righe = await lab_planner_sessions_repo.recent(2)
    assert [r["outcome"] for r in righe] == ["skipped", "call_error"]
    assert righe[1]["errors"] == ["TimeoutError: il gateway"]
    assert righe[1]["hazard"] == "flood" and righe[1]["model"] == "chat"
    tutte = await lab_planner_sessions_repo.recent(10)
    assert tutte[-1]["registered"] == 2 and tutte[-1]["rejected"] == 1

    for i in range(2):
        await lab_proposte_repo.registra_rifiuto(
            "landslide",
            {"kind": "backtest"},
            ["fuori dallo spazio"],
            ipotesi={"id": f"h{i}"},
            prove=[],
            spazio_sha256="0" * 64,
            modello="chat",
        )
    assert await lab_proposte_repo.conta() == 2
