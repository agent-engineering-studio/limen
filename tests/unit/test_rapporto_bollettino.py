"""Il rapporto reale / previsto / bollettino: la parte pura e il testo (#1054)."""

from __future__ import annotations

import csv
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from dpc_radar.bulletins import Bulletin, Zone
from shapely.geometry import MultiPolygon, box

from limen.cli import forecast_vs_bulletin as cli
from limen.core.benchmark import protocollo
from limen.core.catalogo_verita import configurazione
from limen.core.confronto_bollettino import PrevisioneComune, confronta
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import (
    EventoConfrontato,
    ZonaGiorno,
    assegna_episodi,
    riepiloga,
    zone_giorno,
)

ROMA = ZoneInfo("Europe/Rome")
F, A, W = HazardType.LANDSLIDE, HazardType.FLOOD, HazardType.WILDFIRE
GIORNO = date(2026, 12, 26)
QUANDO = datetime(2026, 12, 26, 15, tzinfo=ROMA)
EMESSO = datetime(2026, 12, 25, 15, tzinfo=ROMA)
P = protocollo()


def _comune(istat: str, lon: float, avviso: bool | None = False) -> PrevisioneComune:
    return PrevisioneComune(
        istat=istat,
        nome=istat,
        lon=lon,
        lat=46.5,
        valore=0.4,
        soglia=0.35,
        avviso=avviso,
        calcolata=datetime(2026, 12, 25, 20, tzinfo=UTC),
        regione="it-x",
    )


def _bollettino(ovest: int = 0, est: int = 0, emesso: datetime = EMESSO) -> Bulletin:
    return Bulletin(
        name="x",
        issued=emesso,
        zones=[
            Zone(
                valid=GIORNO,
                name=nome,
                level=grado,
                hydrogeological=grado,
                hydraulic=0,
                thunderstorms=0,
                municipalities=(),
                geometry=MultiPolygon([box(x, 46, x + 1, 47)]),
            )
            for nome, x, grado in (("ovest", 11, ovest), ("est", 12, est))
        ],
    )


def _evento(
    slug: str,
    limen: bool | None,
    grado: int | None,
    *,
    hazard: HazardType = F,
    episodio: str | None = None,
    ora: str = "T1",
) -> EventoConfrontato:
    b = None if grado is None else _bollettino(grado)
    return EventoConfrontato(
        slug=slug,
        hazard=hazard,
        quando=QUANDO,
        luogo=slug,
        precisione_ora=ora,
        episodio=episodio or slug,
        esito=confronta(hazard, QUANDO, [_comune("1", 11.5, limen)], b),
    )


def test_le_zone_contano_i_comuni_e_segnano_gli_eventi() -> None:
    comuni = [_comune("1", 11.2, True), _comune("2", 11.8), _comune("3", 12.5)]
    ovest, est = zone_giorno(F, GIORNO, comuni, _bollettino(est=2), {"3"})
    assert (ovest.zona, ovest.comuni, ovest.comuni_in_avviso) == ("ovest", 2, 1)
    assert ovest.regione == "it-x"
    assert (ovest.limen, ovest.bollettino, ovest.evento) == (True, False, False)
    assert (est.limen, est.bollettino, est.evento) == (False, True, True)


def test_un_comune_sul_confine_sta_in_una_zona_sola() -> None:
    zone = zone_giorno(F, GIORNO, [_comune("1", 12.0)], _bollettino(), set())
    assert [z.comuni for z in zone] == [1, 0]


@pytest.mark.parametrize(
    "guasto",
    [{"avviso": None}, {"calcolata": None}, {"calcolata": datetime(2026, 12, 26, 1, tzinfo=UTC)}],
)
def test_una_zona_misurata_a_meta_non_conta_neanche_se_avvisa(guasto: dict[str, object]) -> None:
    comuni = [_comune("1", 11.2, True), replace(_comune("2", 11.8), **guasto)]  # type: ignore[arg-type]
    ovest = zone_giorno(F, GIORNO, comuni, _bollettino(), set())[0]
    assert ovest.limen is None
    assert not ovest.confrontabile


def test_un_bollettino_del_giorno_stesso_non_da_zone() -> None:
    tardi = _bollettino(emesso=datetime(2026, 12, 26, 9, tzinfo=ROMA))
    assert zone_giorno(F, GIORNO, [_comune("1", 11.5)], tardi, set()) == []


def test_i_quattro_casi_e_i_motivi() -> None:
    eventi = [
        _evento("a", True, 1),
        _evento("b", True, 0),
        _evento("c", False, 1),
        _evento("d", False, 0),
        _evento("e", None, 1),
        _evento("f", True, None),
        _evento("altro", True, 1, hazard=A),
    ]
    r = riepiloga(F, eventi, [], P)
    assert (r.eventi, r.confrontabili, r.episodi, r.sufficiente) == (6, 4, 4, False)
    assert r.casi == {"entrambi": 1, "solo Limen": 1, "solo bollettino": 1, "nessuno": 1}
    assert r.motivi == {"Limen: non misurato": 1, "bollettino: non disponibile": 1}
    assert r.limen.stima == 0.5
    assert r.bollettino is not None and r.bollettino.stima == 0.5
    assert r.differenza is not None and r.differenza.stima == 0.0


def test_il_campione_vuole_eventi_ed_episodi() -> None:
    def r(n: int, episodi: int) -> bool:
        eventi = [_evento(str(i), True, 0, episodio=str(i % episodi)) for i in range(n)]
        return riepiloga(F, eventi, [], P).sufficiente

    assert r(P.min_events, P.min_episodes)
    assert not r(P.min_events - 1, P.min_episodes)
    assert not r(P.min_events, P.min_episodes - 1)


def test_l_anticipo_vuole_l_ora_dell_evento() -> None:
    r = riepiloga(F, [_evento("a", True, 1), _evento("b", True, 1, ora="T2")], [], P)
    # T2 e T3 non hanno un'ora vera.
    # Limen 21:00 e bollettino 15:00 del 25, evento alle 15:00 del 26.
    assert (r.ore_limen, r.ore_bollettino, r.con_ora) == (18.0, 24.0, 1)
    solo = riepiloga(F, [_evento("a", True, 0)], [], P)
    assert (solo.ore_limen, solo.con_ora) == (None, 0)


def _zona(
    comuni: int, limen: int | None, livello: int | None, evento: bool, hazard: HazardType = F
) -> ZonaGiorno:
    return ZonaGiorno(hazard, GIORNO, "z", comuni, limen, livello, evento)


def test_falsi_allarmi_e_tasso_di_base_sulle_stesse_zone() -> None:
    zone = [
        _zona(10, 1, 0, False),
        _zona(30, 0, 1, False),
        _zona(10, 5, 2, True),
        _zona(50, None, 3, False),
    ]
    r = riepiloga(F, [], zone, P)
    assert (r.zone_giorno, r.zone_confrontabili, r.zone_con_evento) == (4, 3, 1)
    assert (r.avvisi_limen.zone, r.avvisi_limen.senza_evento) == (2, 1)
    assert r.avvisi_limen.quota_comuni == pytest.approx(6 / 50)
    assert r.avvisi_bollettino is not None
    assert (r.avvisi_bollettino.zone, r.avvisi_bollettino.falsi) == (2, 0.5)
    assert r.avvisi_bollettino.quota_comuni == pytest.approx(40 / 50)


def test_gli_incendi_si_misurano_senza_bollettino() -> None:
    eventi = [_evento("a", True, 3, hazard=W), _evento("b", False, None, hazard=W)]
    r = riepiloga(W, eventi, [_zona(10, 1, None, False, W)], P)
    assert r.casi == {"visto da Limen": 1, "mancato da Limen": 1}
    assert (r.confrontabili, r.bollettino, r.differenza, r.avvisi_bollettino) == (
        2,
        None,
        None,
        None,
    )
    assert r.avvisi_limen.senza_evento == 1
    assert r.motivi == {}


def test_l_episodio_e_quello_del_catalogo() -> None:
    def e(slug: str, ore: int, regione: str) -> tuple[str, HazardType, datetime, str, str]:
        return (slug, F, QUANDO + timedelta(hours=ore), "1", regione)

    ep = assegna_episodi(
        [e("a", 0, "x"), e("b", 47, "x"), e("c", 96, "x"), e("d", 0, "y")], configurazione()
    )
    assert ep["a"] == ep["b"]
    assert len({ep["a"], ep["c"], ep["d"]}) == 3


def test_senza_campione_il_titolo_e_inconclusive_e_niente_diventa_zero() -> None:
    riepiloghi = [riepiloga(h, [], [], P) for h in HazardType]
    corpo = cli.testo(riepiloghi, GIORNO, GIORNO, [GIORNO], [], P)
    assert corpo.startswith("# INCONCLUSIVE — ")
    assert "| Eventi colti (intervallo 95%) | — | — |" in corpo
    assert "Giorni senza bollettino del giorno prima: 1" in corpo


def test_gli_incendi_da_soli_non_rendono_inconclusivo_il_titolo() -> None:
    pieni = [
        riepiloga(h, [_evento(str(i), True, 1, hazard=h) for i in range(P.min_events)], [], P)
        for h in (F, A)
    ]
    corpo = cli.testo([*pieni, riepiloga(W, [], [], P)], GIORNO, GIORNO, [], [], P)
    assert corpo.startswith("# Limen e il bollettino DPC")


def test_il_csv_ha_i_disaccordi_e_non_gli_accordi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "REPORTS_DIR", tmp_path)
    eventi = [
        _evento("visto", True, 1),
        _evento("perso", False, 0),
        _evento("solo-dpc", False, 2),
        _evento("ignoto", None, 1),
    ]
    zone = [
        _zona(10, 1, 0, False),
        _zona(10, 1, 1, False),
        _zona(10, 1, 0, True),
        _zona(10, None, 1, False),
        _zona(10, 1, None, False, W),
    ]
    md, tabella = cli.scrivi("# x", cli.disaccordi(eventi, zone), GIORNO, GIORNO)
    righe = list(csv.DictReader(tabella.open(encoding="utf-8")))
    assert [(r["slug"], r["caso"]) for r in righe] == [
        ("perso", "nessuno"),
        ("solo-dpc", "solo bollettino"),
        ("", "solo Limen"),
    ]
    assert righe[1]["livello_bollettino"] == "2"
    assert "## Provenienza" in md.read_text(encoding="utf-8")


@pytest.mark.parametrize("avviso", [True, False])
def test_un_evento_misurato_a_meta_resta_fuori_comunque(avviso: bool) -> None:
    comuni = [_comune("1", 11.5, avviso), cli._ignoto("999")]
    e = replace(_evento("a", avviso, 1), esito=confronta(F, QUANDO, comuni, _bollettino(1)))
    r = riepiloga(F, [e], [], P)
    assert (r.eventi, r.confrontabili, r.casi) == (1, 0, {})
    assert r.motivi == {"Limen: assente": 1, "bollettino: comune fuori dalle zone": 1}
    assert cli.disaccordi([e], []) == []


def test_un_campione_piccolo_o_concorde_non_da_un_intervallo() -> None:
    uno = riepiloga(F, [_evento("a", True, 0)], [], P)
    corpo = cli.testo([uno], GIORNO, GIORNO, [], [], P)
    assert "100.0%, campione insufficiente per un intervallo" in corpo
    assert "da 100.0%" not in corpo
    tanti = riepiloga(F, [_evento(str(i), True, 0) for i in range(P.min_events)], [], P)
    assert "episodi tutti concordi" in cli.testo([tanti], GIORNO, GIORNO, [], [], P)


async def test_oggi_non_e_un_giorno_da_contare() -> None:
    with pytest.raises(SystemExit, match="al più a ieri"):
        await cli.run(None, datetime.now(ROMA).date())
