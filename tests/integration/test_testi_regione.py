"""I testi scritti da fuori: si salvano solo se tornano, e non toccano un punteggio."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest

from limen.agents import testi_regione
from limen.agents.testi_regione import TestoRifiutatoError as Rifiutato
from limen.api.dependencies import AppDependencies
from limen.api.jobs.ids import JOB_HOURLY_MONITORING, JOB_NOWCAST_MONITORING
from limen.api.main import build_app_with_deps
from limen.config.settings import Settings
from limen.core.models.hazard import DEFAULT_HAZARD
from limen.data.db import acquire, get_pool
from limen.data.repos import regioni_repo, spiegazioni_repo
from limen.integrations._http import SharedHttpClient
from tests.integration.test_briefing_enrichment_db import _AOI_ID, _RUN_ID, _seed

pytestmark = pytest.mark.integration

_IT = "Il versante resta da guardare con attenzione anche nelle prossime ore di oggi. " * 20
_EN = "The slope still deserves close attention over the next few hours of today. " * 20


async def _corsa(
    assessment_id: int = _RUN_ID, *, job: str = JOB_HOURLY_MONITORING, metriche: str = "hazard"
) -> None:
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO job_runs (job_id, scope, started_at, finished_at, status, metrics, host)
            VALUES ($1, $2, $3, $3, 'ok',
                    jsonb_build_object($6::text, $4::text, 'assessment_id', $5::int), 'prova')
            """,
            job,
            _AOI_ID,
            datetime.now(UTC),
            DEFAULT_HAZARD.value,
            assessment_id,
            metriche,
        )


@pytest.fixture()
async def seeded(reset_db: None) -> AsyncIterator[None]:
    async with acquire() as conn:
        await _seed(conn)
    yield


async def _salva(testo: str = _IT, *, livello: str = "VeryHigh", testo_en: str = _EN) -> None:
    await testi_regione.salva(
        _AOI_ID,
        DEFAULT_HAZARD,
        livello=livello,
        testo=testo,
        testo_en=testo_en,
        modello="claude-opus-5-6",
    )


async def _punteggi() -> list[dict[str, object]]:
    async with acquire() as conn:
        righe = await conn.fetch("SELECT * FROM latest_risk ORDER BY cell_id, hazard_type")
        storico = await conn.fetch("SELECT * FROM risk_assessments ORDER BY cell_id, computed_at")
    return [dict(r) for r in (*righe, *storico)]


async def _declassa() -> None:
    async with acquire() as conn:
        await conn.execute("UPDATE latest_risk SET class = 'High' WHERE class = 'VeryHigh'")


async def test_il_giro_intero_non_tocca_un_punteggio(seeded: None) -> None:
    await _corsa()
    prima = await _punteggi()
    voce = {"aoi_id": _AOI_ID, "hazard": DEFAULT_HAZARD.value, "livello": "VeryHigh"}
    assert voce in await testi_regione.elenco()
    contesto = await testi_regione.contesto(_AOI_ID, DEFAULT_HAZARD)
    assert contesto is not None and contesto["da_scrivere"] is True
    assert "score=0.810" in contesto["numeri"]

    await _salva()

    it = await spiegazioni_repo.leggi(_AOI_ID, DEFAULT_HAZARD)
    en = await spiegazioni_repo.leggi(_AOI_ID, DEFAULT_HAZARD, "en")
    assert it is not None and en is not None
    assert (it.testo, it.modello, it.ripiego, it.run_id) == (
        _IT.strip(),
        "claude-opus-5-6",
        False,
        _RUN_ID,
    )
    assert en.testo == _EN.strip() and en.scritta >= it.scritta
    assert voce not in await testi_regione.elenco()
    assert await _punteggi() == prima


async def test_un_testo_di_ieri_si_riscrive(seeded: None) -> None:
    await _corsa()
    await _salva()
    async with acquire() as conn:
        await conn.execute("UPDATE spiegazioni_regione SET scritta = now() - interval '1 day'")
    assert [v["aoi_id"] for v in await testi_regione.elenco()] == [_AOI_ID]


async def test_un_testo_rifiutato_non_si_salva(seeded: None) -> None:
    with pytest.raises(Rifiutato, match="valutazione recente"):
        await _salva()
    await _corsa()
    with pytest.raises(Rifiutato, match=r"137"):
        await _salva(_IT + "Sono caduti 137 mm.")
    with pytest.raises(Rifiutato, match="classe è cambiata"):
        await _salva(livello="High")
    assert await spiegazioni_repo.leggi(_AOI_ID, DEFAULT_HAZARD) is None


async def test_un_testo_scaduto_o_su_una_classe_passata_non_si_mostra(seeded: None) -> None:
    await _corsa()
    await _salva()
    deps = await AppDependencies.build(
        pool=get_pool(), settings=Settings.model_validate({"enable_insitu": False})
    )
    app = build_app_with_deps(deps)
    app.state.deps, app.state.ready = deps, True

    async def visti(c: httpx.AsyncClient) -> tuple[bool, bool, bool]:
        ultimo = (await c.get(f"/api/aoi/{_AOI_ID}/risk/latest")).json()
        spiegazione = (await c.get(f"/api/aoi/{_AOI_ID}/spiegazione")).json()["spiegazione"]
        regione = next(r for r in await regioni_repo.monitoraggio() if r["aoi_id"] == _AOI_ID)
        return (
            not ultimo["briefing_is_fallback"],
            spiegazione is not None,
            bool(regione["spiegazioni"]),
        )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        assert await visti(c) == (True, True, True)
        async with acquire() as conn:
            await conn.execute("UPDATE spiegazioni_regione SET scritta = now() - interval '25 h'")
        assert await visti(c) == (False, False, False)
        await _salva()
        assert await visti(c) == (True, True, True)
        await _declassa()
        assert await visti(c) == (False, False, False)
    await SharedHttpClient.aclose()
    assert [v["livello"] for v in await testi_regione.elenco()] == ["High"]


async def test_l_inglese_di_prima_non_accompagna_l_italiano_nuovo(seeded: None) -> None:
    await _corsa()
    await _salva()
    await _salva(testo_en="")
    regione = next(r for r in await regioni_repo.monitoraggio() if r["aoi_id"] == _AOI_ID)
    assert regione["spiegazioni"][DEFAULT_HAZARD.value]["traduzioni"] == {}


async def test_vale_anche_un_ricalcolo_dal_radar(seeded: None) -> None:
    """Il nowcast non scrive il pericolo nelle metriche: sono sempre frane."""
    await _corsa(_RUN_ID + 1, job=JOB_NOWCAST_MONITORING, metriche="altro")
    await _salva()
    it = await spiegazioni_repo.leggi(_AOI_ID, DEFAULT_HAZARD)
    assert it is not None and it.run_id == _RUN_ID + 1
