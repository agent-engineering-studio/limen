"""La causa degli errori di Limen: un caso per regola, l'ordine, i dati che mancano (#1055)."""

from __future__ import annotations

import csv
from collections.abc import Set
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from dpc_radar.bulletins import Bulletin, Zone
from shapely.geometry import MultiPolygon, box

from limen.cli import disagreements as cli
from limen.core import cause_disaccordi as cd
from limen.core.confronto_bollettino import ROMA, PrevisioneComune, confronta
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import EventoConfrontato, ZonaGiorno, zone_giorno

F, W = HazardType.LANDSLIDE, HazardType.WILDFIRE
D = date(2026, 12, 26)
R = cd.Regole(rapporto_pioggia=2.0, scarto_mm=20.0, pioggia_evento_mm=20.0)
C = cd.Causa


@pytest.mark.parametrize(
    ("mancato", "altrove", "prevista", "misurata", "attesa"),
    [
        (True, True, 10.0, 90.0, C.LUOGO_O_GIORNO),  # il luogo viene prima del meteo
        (True, False, 20.0, 40.0, C.METEO),  # sul limite: il doppio e 20 mm
        (True, False, 20.0, 39.9, C.SOGLIA),
        (True, False, 60.0, 90.0, C.SOGLIA),  # 30 mm in più, ma non il doppio
        (True, None, 5.0, 90.0, C.NON_SI_SA),  # il luogo sbagliato non è escluso
        (True, False, 5.0, 20.0, C.SOGLIA),  # il quadruplo, ma solo 15 mm in più
        (True, False, 90.0, 10.0, C.SOGLIA),  # prevista di più: non è il meteo a mancare
        (False, False, 40.0, 10.0, C.METEO),
        (False, False, 90.0, 20.0, C.NON_REGISTRATO),  # viene prima del meteo
        (False, False, 25.0, 19.0, C.SOGLIA),
        (False, False, None, 50.0, C.NON_REGISTRATO),
        (True, False, None, 50.0, C.NON_SI_SA),
        (True, False, 50.0, None, C.NON_SI_SA),
        (False, False, 0.0, None, C.NON_SI_SA),
    ],
)
def test_una_causa_per_regola(
    mancato: bool,
    altrove: bool | None,
    prevista: float | None,
    misurata: float | None,
    attesa: cd.Causa,
) -> None:
    pioggia = cd.Pioggia(prevista, misurata)
    assert cd.causa(F, mancato=mancato, altrove=altrove, pioggia=pioggia, r=R) is attesa


def test_le_soglie_vengono_dallo_yaml() -> None:
    assert cd.regole() == R
    larga = replace_regole(scarto_mm=50.0)
    pioggia = cd.Pioggia(20.0, 40.0)
    assert cd.causa(F, mancato=True, altrove=False, pioggia=pioggia, r=larga) is C.SOGLIA


def replace_regole(**cambi: float) -> cd.Regole:
    return R.model_copy(update=cambi)


def test_un_incendio_non_si_spiega_con_la_pioggia() -> None:
    pioggia = cd.Pioggia(0.0, 90.0)
    assert cd.causa(W, mancato=False, altrove=False, pioggia=pioggia, r=R) is C.NON_SI_SA


def test_ogni_causa_ha_un_seguito() -> None:
    assert set(cd.SEGUITO) == set(C)


def _comune(istat: str, lon: float, avviso: bool | None = False) -> PrevisioneComune:
    return PrevisioneComune(
        istat=istat,
        nome=istat,
        lon=lon,
        lat=46.5,
        valore=0.4,
        soglia=0.35,
        avviso=avviso,
        calcolata=datetime(2026, 12, 23, 20, tzinfo=UTC),
        regione="it-x",
    )


def _bollettino(giorno: date) -> Bulletin:
    """Tre zone in fila: ovest tocca centro, centro tocca est."""
    return Bulletin(
        name="x",
        issued=datetime(2026, 12, 23, 15, tzinfo=ROMA),
        zones=[
            Zone(giorno, nome, 0, 0, 0, 0, (), MultiPolygon([box(x, 46, x + 1, 47)]))
            for nome, x in (("ovest", 11), ("centro", 12), ("est", 13))
        ],
    )


def _zone(
    giorno: date = D,
    *,
    avvisi: Set[str] = frozenset(),
    eventi: Set[str] = frozenset(),
    h: HazardType = F,
) -> list[ZonaGiorno]:
    comuni = [_comune(i, lon, i in avvisi) for i, lon in (("1", 11.5), ("2", 12.5), ("3", 13.5))]
    return zone_giorno(h, giorno, comuni, _bollettino(giorno), set(eventi))


def _evento(istat: str, lon: float, avviso: bool | None = False) -> EventoConfrontato:
    quando = datetime(2026, 12, 26, 15, tzinfo=ROMA)
    return EventoConfrontato(
        slug="frana",
        hazard=F,
        quando=quando,
        luogo="qui",
        precisione_ora="T1",
        episodio="e",
        esito=confronta(F, quando, [_comune(istat, lon, avviso)], _bollettino(D)),
    )


def _mancato(zone: list[ZonaGiorno]) -> cd.Causa:
    return next(e.causa for e in cd.errori([_evento("1", 11.5)], zone, R) if e.slug)


def test_l_avviso_accanto_o_il_giorno_vicino_e_luogo_o_giorno() -> None:
    assert [sorted(z.vicine) for z in _zone()] == [[1], [0, 2], [1]]
    assert _mancato(_zone(avvisi={"2"})) is C.LUOGO_O_GIORNO
    assert _mancato(_zone(avvisi={"3"})) is C.NON_SI_SA  # non confina
    for scarto, attesa in ((-1, C.LUOGO_O_GIORNO), (1, C.LUOGO_O_GIORNO), (2, C.NON_SI_SA)):
        altro = _zone(D + timedelta(days=scarto), avvisi={"1"})
        assert _mancato([*_zone(), *altro]) is attesa
    # Accanto e un altro giorno insieme: due scarti, non uno.
    assert _mancato([*_zone(), *_zone(D + timedelta(days=1), avvisi={"2"})]) is C.NON_SI_SA


def test_l_avviso_in_un_altro_comune_della_stessa_zona_e_luogo_sbagliato() -> None:
    comuni = [_comune("1", 11.2), _comune("9", 11.8, True)]
    zone = zone_giorno(F, D, comuni, _bollettino(D), {"1"})
    # Un errore solo: la zona ha avuto un evento, non è un avviso a vuoto.
    assert [e.causa for e in cd.errori([_evento("1", 11.2)], zone, R)] == [C.LUOGO_O_GIORNO]


def test_un_altro_pericolo_non_spiega_l_errore() -> None:
    assert _mancato([*_zone(), *_zone(avvisi={"2"}, h=W)]) is C.NON_SI_SA


def test_un_avviso_senza_evento_guarda_gli_eventi_vicini() -> None:
    trovati = cd.errori([], _zone(avvisi={"1"}, eventi={"2"}), R)
    assert [(e.tipo, e.luogo, e.causa) for e in trovati] == [
        ("avviso senza evento", "ovest (it-x)", C.LUOGO_O_GIORNO)
    ]
    assert cd.errori([], _zone(avvisi={"1"}, eventi={"1"}), R) == []


def test_chi_ha_visto_giusto_non_ha_una_causa_e_chi_non_e_misurato_si() -> None:
    assert cd.errori([_evento("1", 11.5, True)], [], R) == []
    (ignoto,) = cd.errori([_evento("1", 11.5, None)], _zone(avvisi={"2"}), R)[:1]
    assert (ignoto.tipo, ignoto.causa) == ("evento non confrontabile", C.DATO_MANCANTE)


def test_la_pioggia_si_abbina_all_evento_e_alla_zona() -> None:
    piogge = {
        (F, D, "frana"): cd.Pioggia(5.0, 80.0),
        (F, D, "est (it-x)"): cd.Pioggia(80.0, 5.0),
    }
    evento, zone = _evento("1", 11.5), _zone(avvisi={"3"})
    accanto = [*_zone(D - timedelta(days=1)), *_zone(D + timedelta(days=1))]
    trovati = cd.errori([evento], [*zone, *accanto], R, piogge)
    assert [e.causa for e in trovati] == [C.METEO, C.METEO]
    # Senza i giorni accanto, o con la zona vicina non misurata, il luogo non è escluso.
    assert {e.causa for e in cd.errori([evento], zone, R, piogge)} == {C.NON_SI_SA}
    buco = [replace(z, comuni_in_avviso=None) if z.zona == "centro" else z for z in zone]
    assert cd.errori([evento], [*buco, *accanto], R, piogge)[0].causa is C.NON_SI_SA


def _senza_misura() -> ZonaGiorno:
    return replace(_zone()[0], comuni_in_avviso=None)


def test_un_evento_non_confrontabile_non_e_un_errore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli.confronto, "REPORTS_DIR", tmp_path)
    trovati = cd.errori([_evento("1", 11.5, None)], [], R)
    corpo = cli.testo(trovati, cli.confronto.Raccolta(D, D, [], [], [], [D]))
    assert "Errori: 0. Eventi non confrontabili, a parte: 1." in corpo
    assert "0 zone-giorno misurate su 0" in corpo


def test_il_rapporto_e_il_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.confronto, "REPORTS_DIR", tmp_path)
    trovati = cd.errori([_evento("1", 11.5)], _zone(avvisi={"2"}), R)
    r = cli.confronto.Raccolta(D, D, [], [*_zone(), _senza_misura()], [D], [])
    md, tabella = cli.scrivi(trovati, r)
    corpo = md.read_text(encoding="utf-8")
    assert "## Provenienza" in corpo
    assert "3 zone-giorno misurate su 4; giorni senza bollettino: 1" in corpo
    assert "| luogo o giorno sbagliato | 1 | 0 | 0 | nuovo fact-check di luogo e giorno |" in corpo
    righe = list(csv.DictReader(tabella.open(encoding="utf-8")))
    assert righe[0]["causa"] == "luogo o giorno sbagliato"
    assert righe[0]["slug"] == "frana"
    assert replace(trovati[0], causa=C.SOGLIA).seguito.startswith("bozza di esperimento")
