"""I candidati della raccolta dalla stampa (migrazione 084, #347)."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

import pytest
from shapely.geometry import Point

from limen.api.jobs import raccolta_eventi as job
from limen.cli.registra_verifica import registra
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import candidati_eventi_repo
from limen.data.repos.candidati_eventi_repo import Candidato, Salvato, fondi, risolvi_comuni
from limen.data.repos.verifiche_eventi_repo import VerificaEvento

pytestmark = pytest.mark.integration

_BASE = Candidato(
    hazard=HazardType.LANDSLIDE,
    giorno=date(2026, 10, 28),
    parte="ignota",
    luogo="ex SS 303 a Lacedonia",
    regione="Campania",
    nomi_comuni=("Lacedonia",),
    fonti=({"testata": "Orticalab", "titolo": "Frana a Lacedonia", "url": "u1"},),
)


async def _innesco(id_: int) -> str:
    async with acquire() as conn:
        return str(await conn.fetchval("SELECT innesco FROM candidati_eventi WHERE id = $1", id_))


async def test_l_innesco_si_prende_quando_un_titolo_lo_dice(
    reset_db: None, pg_pool: object
) -> None:
    primo = await fondi(_BASE)
    assert await _innesco(primo.id) == "ignoto"
    detto = replace(
        _BASE, innesco="pioggia", fonti=({"testata": "Il Mattino", "titolo": "t", "url": "u2"},)
    )
    assert (await fondi(detto)).id == primo.id
    assert await _innesco(primo.id) == "pioggia"
    # Un innesco già detto non lo cambia un titolo che dice altro, né uno che tace.
    for innesco in ("sisma", "ignoto"):
        await fondi(replace(detto, innesco=innesco))
        assert await _innesco(primo.id) == "pioggia"
    nuovo = await fondi(replace(_BASE, nomi_comuni=("Bisaccia",), innesco="lavori"))
    assert await _innesco(nuovo.id) == "lavori"


async def test_il_giorno_dopo_una_seconda_testata_si_unisce(
    reset_db: None, pg_pool: object
) -> None:
    primo = await fondi(_BASE)
    assert primo.testate == 1
    secondo = await fondi(
        replace(
            _BASE,
            giorno=date(2026, 10, 29),
            nomi_comuni=("lacedonia",),
            fonti=(
                {"testata": "Orticalab", "titolo": "Frana a Lacedonia", "url": "u1"},
                {"testata": "Il Mattino", "titolo": "Lacedonia, strada chiusa", "url": "u2"},
            ),
        )
    )
    assert secondo.id == primo.id
    # Il giorno resta quello della prima notizia, non del titolo uscito dopo.
    assert secondo.giorno == date(2026, 10, 28)
    assert [f["url"] for f in secondo.fonti] == ["u1", "u2"]
    assert secondo.testate == 2
    # Un altro pericolo, o un altro comune, è un altro candidato.
    assert (await fondi(replace(_BASE, hazard=HazardType.FLOOD))).id != primo.id
    assert (await fondi(replace(_BASE, nomi_comuni=("Bisaccia",)))).id != primo.id
    # Un'altra frana nello stesso comune, su un'altra strada, con un altro
    # giornale: non conferma la prima.
    altra = await fondi(
        replace(
            _BASE,
            luogo="via Roma a Lacedonia",
            fonti=({"testata": "Irpinia News", "titolo": "Frana in via Roma", "url": "u9"},),
        )
    )
    assert altra.id != primo.id and altra.testate == 1
    # Una regione che mancava arriva con la notizia dopo.
    senza = await fondi(replace(_BASE, nomi_comuni=("Castro",), regione=None))
    con = await fondi(replace(_BASE, nomi_comuni=("Castro",), regione="Puglia"))
    assert (con.id, con.regione) == (senza.id, "Puglia")
    # Castro in un'altra regione: un omonimo, non una seconda fonte.
    assert (await fondi(replace(_BASE, regione="Lombardia"))).id != primo.id


async def test_gli_omonimi_si_sciolgono_con_la_regione(reset_db: None, pg_pool: object) -> None:
    async with acquire() as conn:
        for aoi in ("it-lombardia", "it-puglia"):
            await conn.execute(
                "INSERT INTO aoi (id, name, kind, geom) VALUES ($1, $1, 'region',"
                "ST_Multi(ST_MakeEnvelope(9, 40, 10, 41, 4326)))",
                aoi,
            )
        for istat, aoi in (("016001", "it-lombardia"), ("075001", "it-puglia")):
            await conn.execute(
                "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ($1, 'Castro', $2,"
                "ST_Multi(ST_MakeEnvelope(9, 40, 9.1, 40.1, 4326)))",
                istat,
                aoi,
            )
    assert await risolvi_comuni(("Castro",), "Puglia") == ["075001"]
    assert await risolvi_comuni(("castro",), None) == []
    assert await risolvi_comuni(("Castro", "Nessuno"), "Puglia") == []
    # Il solo Castro in archivio è lombardo: un evento pugliese resta irrisolto.
    async with acquire() as conn:
        await conn.execute("DELETE FROM comuni WHERE istat_code = '075001'")
    assert await risolvi_comuni(("Castro",), "Puglia") == []
    assert await risolvi_comuni(("Castro",), None) == ["016001"]


async def test_il_lock_della_raccolta_sta_fuori_dal_pool(reset_db: None, pg_pool: object) -> None:
    from limen.api.jobs.raccolta_eventi import _UNA_ALLA_VOLTA
    from limen.data.db import connessione_dedicata

    async with connessione_dedicata() as prima:
        assert await prima.fetchval("SELECT pg_try_advisory_lock($1)", _UNA_ALLA_VOLTA)
        # Il pool resta libero per il lavoro che il lock protegge...
        async with acquire() as conn:
            assert await conn.fetchval("SELECT 1") == 1
        # ...e una seconda raccolta trova il lock preso.
        async with connessione_dedicata() as seconda:
            assert not await seconda.fetchval("SELECT pg_try_advisory_lock($1)", _UNA_ALLA_VOLTA)


async def test_i_candidati_prenotati_e_non_finiti_si_ritrovano(
    reset_db: None, pg_pool: object
) -> None:
    from limen.data.repos.candidati_eventi_repo import in_sospeso, prenota, segna

    salvato = await fondi(_BASE)
    assert await in_sospeso() == []
    await prenota(salvato.id, comuni=["064041"], slug="2026-10-28-frana-lacedonia")
    sospesi = await in_sospeso()
    assert [(h, s.slug) for h, s in sospesi] == [
        (HazardType.LANDSLIDE, "2026-10-28-frana-lacedonia")
    ]
    await segna(
        salvato.id, stato="verificato", comuni=["064041"], slug="2026-10-28-frana-lacedonia"
    )
    assert await in_sospeso() == []


_A_MANO = VerificaEvento(
    slug="2026-10-28-frana-lacedonia",
    hazard=HazardType.LANDSLIDE,
    esito="anticipata",
    evento_at=datetime(2026, 10, 28, 6, 40, tzinfo=UTC),
    precisione_ora="T1",
    luogo="SS 303 km 12",
    regione="Campania",
    comuni=("064041",),
    punto=Point(15.41, 41.01),
    precisione_luogo="P1",
    fonti=({"testata": "Vigili del fuoco", "url": "u9"},),
    misura={"anticipo_ore_moderato": 30},
)


async def _candidato_con_due_testate() -> Salvato:
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO aoi (id, name, kind, geom) VALUES
                ('it-campania', 'Campania', 'region',
                 ST_Multi(ST_MakeEnvelope(15, 40, 16, 42, 4326)))
            """
        )
        await conn.execute(
            """
            INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES
                ('064041', 'Lacedonia', 'it-campania',
                 ST_Multi(ST_MakeEnvelope(15.4, 41.0, 15.6, 41.2, 4326)))
            """
        )
    return await fondi(
        replace(_BASE, fonti=(*_BASE.fonti, {"testata": "Il Mattino", "titolo": "t", "url": "u2"}))
    )


async def _riprendi() -> Counter[str]:
    esiti: Counter[str] = Counter()
    for hazard, salvato in await candidati_eventi_repo.in_sospeso():
        await job._verifica(hazard, salvato, esiti)
    return esiti


async def _scaduto(*_: Any, **__: Any) -> None:
    raise TimeoutError


async def _solo_quella_a_mano() -> None:
    """La verifica e la frana sono quelle scritte a mano, e il candidato vi è collegato."""
    async with acquire() as conn:
        verifica = await conn.fetchrow(
            "SELECT luogo, evento_at, precisione_ora, precisione_luogo, fonti->0->>'testata' AS f "
            "FROM verifiche_eventi"
        )
        frana = await conn.fetchrow(
            "SELECT event_time, temporal_accuracy, geographic_accuracy FROM landslide_events"
        )
        candidato = await conn.fetchrow("SELECT stato, slug FROM candidati_eventi")
    assert tuple(verifica) == (_A_MANO.luogo, _A_MANO.evento_at, "T1", "P1", "Vigili del fuoco")
    assert tuple(frana) == (_A_MANO.evento_at, "T1", "P1")
    assert tuple(candidato) == ("verificato", _A_MANO.slug)


@pytest.mark.parametrize("solo_nuovi", [True, False])
async def test_un_fact_check_scritto_durante_la_misura_resta(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch, solo_nuovi: bool
) -> None:
    salvato = await _candidato_con_due_testate()
    vera = job.anticipo_repo.misura

    async def misura(**kw: Any) -> dict[str, Any]:
        await registra([_A_MANO], solo_nuovi=solo_nuovi)
        return await vera(**kw)

    monkeypatch.setattr(job.anticipo_repo, "misura", misura)
    esiti: Counter[str] = Counter()
    await job._verifica(HazardType.LANDSLIDE, salvato, esiti)
    assert esiti == {"gia_verificato": 1}
    await _solo_quella_a_mano()


@pytest.mark.parametrize("solo_nuovi", [True, False])
async def test_un_fact_check_scritto_dopo_un_giro_interrotto_resta(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch, solo_nuovi: bool
) -> None:
    salvato = await _candidato_con_due_testate()
    with monkeypatch.context() as m:
        m.setattr(job.anticipo_repo, "misura", _scaduto)
        with pytest.raises(TimeoutError):
            await job._verifica(HazardType.LANDSLIDE, salvato, Counter())
    await registra([_A_MANO], solo_nuovi=solo_nuovi)
    assert await _riprendi() == {"gia_verificato": 1}
    await _solo_quella_a_mano()


async def test_una_scrittura_interrotta_non_lascia_mezza_verifica(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    salvato = await _candidato_con_due_testate()
    with monkeypatch.context() as m:
        m.setattr(job, "landslide_upsert", _scaduto)
        with pytest.raises(TimeoutError):
            await job._verifica(HazardType.LANDSLIDE, salvato, Counter())
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM verifiche_eventi") == 0
    assert sum((await _riprendi()).values()) == 1
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM verifiche_eventi") == 1
        assert await conn.fetchval("SELECT count(*) FROM landslide_events") == 1
        assert await conn.fetchval("SELECT stato FROM candidati_eventi") == "verificato"


async def test_una_correzione_a_mano_dopo_una_scrittura_interrotta_resta(
    reset_db: None, pg_pool: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    salvato = await _candidato_con_due_testate()
    with monkeypatch.context() as m:
        m.setattr(job, "landslide_upsert", _scaduto)
        with pytest.raises(TimeoutError):
            await job._verifica(HazardType.LANDSLIDE, salvato, Counter())
    await registra([_A_MANO], solo_nuovi=False)
    await _riprendi()
    await _solo_quella_a_mano()
