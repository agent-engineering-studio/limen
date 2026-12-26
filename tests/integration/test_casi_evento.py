"""I casi veri via MCP e l'archivio dei bollettini (#1058), contro un Postgres vero."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from dpc_radar.bulletins import Bulletin, Zone
from shapely.geometry import MultiPolygon, box

from limen.cli.seed import run as run_seed
from limen.core import casi_evento
from limen.core.models.hazard import HazardType
from limen.data.db import acquire
from limen.data.repos import dpc_archivio_repo
from limen.integrations.dpc import sync_bollettini
from limen.mcp import server
from limen.mcp.tools import ADMIN_TOKEN_ENV
from tests.conftest import SEED_SMALL_AOI

pytestmark = pytest.mark.integration

_ZONA = MultiPolygon([box(14.9, 40.9, 15.3, 41.3)])
_ALTRA = MultiPolygon([box(9.0, 45.0, 9.5, 45.5)])
_FONTI = [
    {"testata": "Uno", "titolo": "Frana sulla provinciale", "url": "https://www.uno.it/a"},
    {"testata": "Due", "titolo": "Strada chiusa per una frana", "url": "https://due.it/b"},
]


def _bollettino(nome: str, *, ora: int = 14, livello: int = 1) -> Bulletin:
    giorno = date(int(nome[:4]), int(nome[4:6]), int(nome[6:8]))
    zone = [
        Zone(valido, "Centro", grado, grado, 0, 2, (), forma)
        for valido in (giorno, date.fromordinal(giorno.toordinal() + 1))
        # Due zone con lo stesso nome: restano due righe.
        for grado, forma in ((livello, _ZONA), (0, _ALTRA))
    ]
    emesso = datetime(giorno.year, giorno.month, giorno.day, ora, tzinfo=UTC)
    # Come `dpc_radar`: il nome del bollettino è quello del file senza il suffisso.
    return Bulletin(name=nome.removesuffix("_today.json"), issued=emesso, zones=zone)


@pytest.fixture()
async def comune(reset_db: None, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    await run_seed(only=[SEED_SMALL_AOI])
    monkeypatch.setenv(ADMIN_TOKEN_ENV, "giusto")
    async with acquire() as conn:
        await conn.execute(
            "INSERT INTO comuni (istat_code, name, aoi_id, geom) VALUES ('999301', 'Prova', $1,"
            " ST_Multi(ST_MakeEnvelope(15, 41, 15.1, 41.1, 4326)))",
            SEED_SMALL_AOI,
        )
        await conn.execute(
            "INSERT INTO comune_alerts (istat_code, hazard_type, day, horizon_h, value, cutoff,"
            " alert, computed_at) VALUES ('999301', 'landslide', '2026-12-20', 24, 0.5, 0.35,"
            " true, '2026-12-19T17:00Z')"
        )
    yield
    async with acquire() as conn:
        await conn.execute("DELETE FROM verifiche_eventi WHERE slug LIKE 'prova-%'")
        await conn.execute("DELETE FROM landslide_events WHERE id LIKE 'stampa:prova-%'")
        await conn.execute("DELETE FROM comune_alerts WHERE istat_code = '999301'")
        await conn.execute("DELETE FROM comuni WHERE istat_code = '999301'")
        await conn.execute("TRUNCATE dpc_bollettini, dpc_zone_forme CASCADE")


async def test_ogni_bollettino_resta_com_era(comune: None) -> None:
    assert await dpc_archivio_repo.scrivi(_bollettino("20261219_1400_today.json"))
    assert await dpc_archivio_repo.scrivi(_bollettino("20261220_1400_today.json", livello=3))
    assert not await dpc_archivio_repo.scrivi(_bollettino("20261219_1400_today.json", livello=2))
    vigilia = await dpc_archivio_repo.del_giorno(date(2026, 12, 19))
    assert vigilia is not None and len(vigilia.zones) == 4
    zona = vigilia.zone_at(15.05, 41.05, date(2026, 12, 20))
    assert zona is not None and (zona.hydrogeological, zona.thunderstorms) == (1, 2)
    assert await dpc_archivio_repo.del_giorno(date(2026, 12, 18)) is None
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM dpc_zone_forme") == 2


async def test_il_giorno_del_bollettino_e_quello_italiano(comune: None) -> None:
    # Le 23:30 UTC del 19 sono già il 20 in Italia.
    tardi = _bollettino("20261220_0030_today.json")
    await dpc_archivio_repo.scrivi(
        Bulletin(tardi.name, datetime(2026, 12, 19, 23, 30, tzinfo=UTC), tardi.zones)
    )
    assert await dpc_archivio_repo.del_giorno(date(2026, 12, 19)) is None
    assert await dpc_archivio_repo.del_giorno(date(2026, 12, 20)) is not None


async def test_l_archivio_si_importa_una_volta_sola(
    comune: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    nomi = [f"202612{g}_1400_today.json" for g in (17, 18, 19, 20)]
    chiesti: list[str] = []

    async def elenco() -> list[str]:
        return nomi

    async def scarica(nome: str) -> Bulletin | None:
        chiesti.append(nome)
        return None if nome == nomi[2] and len(chiesti) <= 3 else _bollettino(nome)

    monkeypatch.setattr(sync_bollettini, "nomi", elenco)
    monkeypatch.setattr(sync_bollettini, "scarica", scarica)
    prima = await server.tool_bulletin_archive("giusto", "2026-12-18", "2026-12-20")
    assert (prima["importati"], prima["non_letti"]) == (2, [nomi[2]])
    dopo = await server.tool_bulletin_archive("giusto", "2026-12-18", "2026-12-20")
    assert (dopo["importati"], dopo["gia_presenti"], dopo["non_letti"]) == (1, 2, [])
    assert nomi[0] not in chiesti and len(chiesti) == 4


async def test_la_fonte_non_raggiungibile_si_dice(
    comune: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def niente() -> list[str]:
        return []

    monkeypatch.setattr(sync_bollettini, "nomi", niente)
    assert "error" in await server.tool_bulletin_archive("giusto")


def _evento(**altro: Any) -> dict[str, Any]:
    return {
        "quando": "2026-12-20T15:00+01:00",
        "precisione_ora": "T1",
        "luogo": "Prova",
        "comuni": ["999301"],
    } | altro


async def test_un_caso_dice_chi_avvisava_e_che_cosa_manca(comune: None) -> None:
    senza = await server.tool_case_check("999301", "landslide", "2026-12-20T15:00+01:00")
    assert senza["caso"] == "non confrontabile"
    assert senza["mancano"] == ["il bollettino del giorno prima, in archivio"]
    await dpc_archivio_repo.scrivi(_bollettino("20261219_1400_today.json", livello=0))
    con = await server.tool_case_check("999301", "landslide", "2026-12-20T15:00+01:00")
    assert (con["caso"], con["mancano"]) == ("solo Limen", [])
    altro_giorno = await server.tool_case_check("999301", "landslide", "2026-12-22T15:00+01:00")
    assert altro_giorno["limen"]["avviso"] is None
    assert any("assente" in m for m in altro_giorno["mancano"])
    ignoto = await server.tool_case_check("000000", "landslide", "2026-12-20T15:00+01:00")
    assert any("sconosciuto" in m for m in ignoto["mancano"])
    assert "error" in await server.tool_case_check("999301", "landslide", "2026-12-20T15:00")


async def test_un_evento_si_registra_una_volta_con_la_misura_di_limen(comune: None) -> None:
    await dpc_archivio_repo.scrivi(_bollettino("20261219_1400_today.json"))
    fatto = await server.tool_event_record("giusto", "prova-1", "landslide", _evento(), _FONTI)
    assert fatto["registrato"] is True
    assert (fatto["caso"], fatto["mancano"]) == ("entrambi", [])
    # Senza valutazioni salvate non è «mancata»: non si può verificare.
    assert fatto["esito"] == "non_verificabile"
    ancora = await server.tool_event_record("giusto", "prova-2", "landslide", _evento(), _FONTI)
    assert ancora == {"registrato": False, "gia_presente": "prova-1"}
    dal = date(2026, 12, 1)
    elenco = await casi_evento.elenco(HazardType.LANDSLIDE, dal, 20)
    assert [c["slug"] for c in elenco["casi"]] == ["prova-1"]
    assert elenco["casi"][0]["caso"] == "entrambi"
    assert (await casi_evento.elenco(HazardType.FLOOD, dal, 20))["casi"] == []
    assert "casi" in await server.tool_case_list("landslide")
    async with acquire() as conn:
        assert await conn.fetchval(
            "SELECT count(*) FROM landslide_events WHERE id = 'stampa:prova-1'"
        )


@pytest.mark.parametrize(
    ("evento", "fonti", "motivo"),
    [
        (_evento(), _FONTI[:1], "due testate"),
        # Un articolo ricopiato da un'altra testata è sempre una fonte sola.
        (_evento(), [_FONTI[0], _FONTI[1] | {"titolo": _FONTI[0]["titolo"]}], "due testate"),
        (_evento(), [{"testata": "senza url", "titolo": "x"}], "url"),
        (_evento(), [{"url": "https://uno.it/a"}, {"url": "https://due.it/b"}], "testata"),
        (_evento(comuni=["000000"]), _FONTI, "sconosciuti"),
        (_evento(quando="2099-01-01T00:00+01:00"), _FONTI, "futuro"),
        (_evento(quando="2026-12-20T15:00"), _FONTI, "senza fuso"),
        (_evento(misura={"anticipo_ore_moderato": 48}), _FONTI, "misura"),
    ],
)
async def test_un_evento_senza_i_fatti_non_entra(
    comune: None, evento: dict[str, Any], fonti: list[dict[str, Any]], motivo: str
) -> None:
    esito = await server.tool_event_record("giusto", "prova-3", "landslide", evento, fonti)
    assert esito["registrato"] is False and motivo in esito["motivo"]
    async with acquire() as conn:
        assert not await conn.fetchval("SELECT count(*) FROM verifiche_eventi")


async def test_un_codice_ignoto_non_diventa_nessuno_avvisava(comune: None) -> None:
    async with acquire() as conn:
        await conn.execute(
            "UPDATE comune_alerts SET alert = false, value = 0 WHERE istat_code = '999301'"
        )
    await dpc_archivio_repo.scrivi(_bollettino("20261219_1400_today.json", livello=0))
    quando = "2026-12-20T15:00+01:00"
    solo = await server.tool_case_check("999301", "landslide", quando)
    assert (solo["caso"], solo["mancano"]) == ("nessuno", [])
    misto = await server.tool_case_check("999301,000000", "landslide", quando)
    assert misto["caso"] == "non confrontabile"
    assert (misto["limen"]["avviso"], misto["bollettino"]["avviso"]) == (None, None)
    assert any("sconosciuto" in m for m in misto["mancano"])


async def test_l_aggiornamento_non_letto_non_lascia_valere_quello_prima(
    comune: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    nomi = ["20261219_1400_today.json", "20261219_1800_today.json"]
    letti = {nomi[0]: _bollettino(nomi[0], livello=0)}

    async def elenco() -> list[str]:
        return nomi

    async def scarica(nome: str) -> Bulletin | None:
        return letti.get(nome)

    monkeypatch.setattr(sync_bollettini, "nomi", elenco)
    monkeypatch.setattr(sync_bollettini, "scarica", scarica)
    prima = await server.tool_bulletin_archive("giusto", "2026-12-19", "2026-12-19")
    assert prima["non_letti"] == [nomi[1]]
    assert await dpc_archivio_repo.del_giorno(date(2026, 12, 19)) is None
    letti[nomi[1]] = _bollettino(nomi[1], ora=18, livello=1)
    dopo = await server.tool_bulletin_archive("giusto", "2026-12-19", "2026-12-19")
    assert (dopo["importati"], dopo["gia_presenti"]) == (1, 1)
    vigilia = await dpc_archivio_repo.del_giorno(date(2026, 12, 19))
    assert vigilia is not None and vigilia.name == "20261219_1800"


async def test_due_registrazioni_insieme_fanno_un_evento_solo(comune: None) -> None:
    esiti = await asyncio.gather(
        *(
            server.tool_event_record("giusto", f"prova-{n}", "landslide", _evento(), _FONTI)
            for n in ("a", "b", "c")
        )
    )
    assert sorted(e["registrato"] for e in esiti) == [False, False, True]
    async with acquire() as conn:
        assert await conn.fetchval("SELECT count(*) FROM verifiche_eventi") == 1


async def test_uno_slug_vuoto_si_rifiuta(comune: None) -> None:
    esito = await server.tool_event_record("giusto", "", "landslide", _evento(), _FONTI)
    assert esito["registrato"] is False and "slug" in esito["motivo"]
