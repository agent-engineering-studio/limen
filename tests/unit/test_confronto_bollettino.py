"""Un evento contro le due previsioni del giorno prima: la parte pura (#1054)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from dpc_radar.bulletins import Bulletin, Zone
from shapely.geometry import MultiPolygon, box

from limen.core.confronto_bollettino import PrevisioneComune, confronta
from limen.core.models.hazard import HazardType
from limen.integrations.dpc import bollettini

ROMA = ZoneInfo("Europe/Rome")
F = HazardType.LANDSLIDE
QUANDO = datetime(2026, 12, 26, 15, tzinfo=ROMA)
LIMEN = PrevisioneComune(
    istat="1",
    nome="a",
    lon=11.5,
    lat=46.5,
    valore=0.4,
    soglia=0.35,
    avviso=True,
    calcolata=datetime(2026, 12, 25, 17, 45, tzinfo=UTC),
)


def _zona(idrogeologico: int, idraulico: int = 0, temporali: int = 0) -> Zone:
    return Zone(
        valid=date(2026, 12, 26),
        name="Z",
        level=max(idrogeologico, idraulico, temporali),
        hydrogeological=idrogeologico,
        hydraulic=idraulico,
        thunderstorms=temporali,
        municipalities=(),
        geometry=MultiPolygon([box(11, 46, 12, 47)]),
    )


def _bollettino(*zone: Zone, emesso: datetime | None = None) -> Bulletin:
    return Bulletin(
        name="20261225_1500",
        issued=emesso or datetime(2026, 12, 25, 15, tzinfo=ROMA),
        zones=list(zone),
    )


@pytest.mark.parametrize(
    ("limen", "grado", "caso"),
    [
        (True, 1, "entrambi"),
        (True, 0, "solo Limen"),
        (False, 2, "solo bollettino"),
        (False, 0, "nessuno"),
        (None, 1, "non confrontabile"),
    ],
)
def test_i_quattro_casi_e_il_non_misurato(limen: bool | None, grado: int, caso: str) -> None:
    assert (
        confronta(F, QUANDO, [replace(LIMEN, avviso=limen)], _bollettino(_zona(grado)))["caso"]
        == caso
    )


def test_senza_bollettino_non_e_verde() -> None:
    for b in (None, _bollettino(_zona(0), emesso=datetime(2026, 12, 26, 9, tzinfo=ROMA))):
        esito = confronta(F, QUANDO, [LIMEN], b)
        assert esito["bollettino"] == {"stato": "non disponibile", "avviso": None}
        assert esito["caso"] == "non confrontabile"


def test_gli_incendi_non_sono_coperti() -> None:
    esito = confronta(HazardType.WILDFIRE, QUANDO, [LIMEN], _bollettino(_zona(3)))
    assert esito["bollettino"]["stato"] == "non coperto"
    assert esito["limen"]["avviso"] is True


def test_un_comune_fuori_dalle_zone_non_e_calmo() -> None:
    fuori = replace(LIMEN, istat="2", lon=9.0)
    esito = confronta(F, QUANDO, [LIMEN, fuori], _bollettino(_zona(0)))
    assert esito["bollettino"]["avviso"] is None
    assert confronta(F, QUANDO, [LIMEN, fuori], _bollettino(_zona(1)))["bollettino"]["avviso"]


def test_ogni_pericolo_legge_il_suo_rischio() -> None:
    fiume = _bollettino(_zona(0, idraulico=2))
    assert confronta(F, QUANDO, [LIMEN], fiume)["bollettino"]["avviso"] is False
    assert confronta(HazardType.FLOOD, QUANDO, [LIMEN], fiume)["bollettino"]["avviso"] is True
    solo_temporali = _bollettino(_zona(0, temporali=1))
    assert confronta(F, QUANDO, [LIMEN], solo_temporali)["bollettino"]["avviso"] is False


def test_una_previsione_scritta_il_giorno_stesso_non_conta() -> None:
    tardi = replace(LIMEN, calcolata=datetime(2026, 12, 25, 23, 1, tzinfo=UTC))
    esito = confronta(F, QUANDO, [tardi], _bollettino(_zona(1)))
    assert esito["limen"]["avviso"] is None
    [riga] = esito["limen"]["comuni"]
    assert (riga["valore"], riga["stato"]) == (None, "scritta a giorno iniziato")
    mai = replace(LIMEN, avviso=None, valore=None, calcolata=None)
    assert confronta(F, QUANDO, [mai], None)["limen"]["comuni"][0]["stato"] == "assente"


def test_sotto_moderato_non_diventa_un_punteggio_zero() -> None:
    sotto = replace(LIMEN, valore=0.0, avviso=False)
    [riga] = confronta(F, QUANDO, [sotto], None)["limen"]["comuni"]
    assert (riga["valore"], riga["avviso"], riga["soglia"]) == (None, False, 0.35)


def test_il_giorno_e_quello_italiano() -> None:
    notte = datetime(2026, 12, 25, 23, 30, tzinfo=UTC)
    assert confronta(F, notte, [LIMEN], None)["evento"]["giorno"] == "2026-12-26"


async def test_il_bollettino_del_giorno_e_l_ultimo_emesso(monkeypatch: pytest.MonkeyPatch) -> None:
    chiesti: list[str] = []

    async def nomi() -> list[str]:
        return [f"{n}_today.json" for n in ("20261224_1500", "20261225_1445", "20261225_2210")]

    async def scarica(nome: str) -> Bulletin:
        chiesti.append(nome)
        return _bollettino(_zona(0))

    monkeypatch.setattr(bollettini, "nomi", nomi)
    monkeypatch.setattr(bollettini, "scarica", scarica)
    assert await bollettini.del_giorno(date(2026, 12, 25)) is not None
    assert await bollettini.del_giorno(date(2026, 12, 23)) is None
    assert chiesti == ["20261225_2210_today.json"]
