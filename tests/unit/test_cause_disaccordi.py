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
from limen.integrations.dpc.merging_archive import MergingArchive
from limen.integrations.openmeteo import run_archive

F, W = HazardType.LANDSLIDE, HazardType.WILDFIRE
D = date(2026, 12, 26)
R = cd.Regole(rapporto_pioggia=2.0, scarto_mm=20.0, pioggia_evento_mm=20.0, ritardo_corsa_ore=9)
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
        (F, D, 2): cd.Pioggia(80.0, 5.0),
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
    corpo = cli.testo(trovati, cli.confronto.Raccolta(D, D, [], [], [], [D], []))
    assert "Errori: 0. Eventi non confrontabili, a parte: 1." in corpo
    assert "0 zone-giorno misurate su 0" in corpo


def test_il_rapporto_e_il_csv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.confronto, "REPORTS_DIR", tmp_path)
    trovati = cd.errori([_evento("1", 11.5)], _zone(avvisi={"2"}), R)
    r = cli.confronto.Raccolta(D, D, [], [*_zone(), _senza_misura()], [D], [], [])
    md, tabella = cli.scrivi(trovati, r)
    corpo = md.read_text(encoding="utf-8")
    assert "## Provenienza" in corpo
    assert "3 zone-giorno misurate su 4; giorni senza bollettino: 1" in corpo
    assert "| luogo o giorno sbagliato | 1 | 0 | 0 | nuovo fact-check di luogo e giorno |" in corpo
    righe = list(csv.DictReader(tabella.open(encoding="utf-8")))
    assert righe[0]["causa"] == "luogo o giorno sbagliato"
    assert righe[0]["slug"] == "frana"
    assert replace(trovati[0], causa=C.SOGLIA).seguito.startswith("bozza di esperimento")


def test_il_giorno_e_quello_italiano_anche_al_cambio_dell_ora() -> None:
    ore = cd.ore_del_giorno(D)
    # Ogni ora ha per nome la sua fine: la prima finisce all'01 italiana, 00 UTC.
    assert (ore[0], ore[-1], len(ore)) == (
        datetime(2026, 12, 26, 0, tzinfo=UTC),
        datetime(2026, 12, 26, 23, tzinfo=UTC),
        24,
    )
    assert len(cd.ore_del_giorno(date(2026, 3, 29))) == 23
    assert len(cd.ore_del_giorno(date(2026, 10, 25))) == 25


def test_un_ora_mancante_non_e_zero() -> None:
    ore = cd.ore_del_giorno(D)
    serie: dict[datetime, float | None] = dict.fromkeys(ore, 1.0)
    assert cd.totale({**serie, ore[0] - timedelta(hours=1): 99.0}, D) == 24.0
    assert cd.totale(dict.fromkeys(ore, 0.0), D) == 0.0
    assert cd.totale({**serie, ore[5]: None}, D) is None
    assert cd.totale(dict(list(serie.items())[1:]), D) is None


@pytest.mark.parametrize(
    ("ora", "attesa"),
    [(21, (25, 12)), (20, (25, 6)), (9, (25, 0)), (8, (24, 18))],
)
def test_la_corsa_e_quella_che_limen_poteva_avere(ora: int, attesa: tuple[int, int]) -> None:
    corsa = cd.corsa_disponibile(datetime(2026, 12, 25, ora, 30, tzinfo=UTC), R, ogni_ore=6)
    assert (corsa.day, corsa.hour, corsa.minute) == (*attesa, 0)


def test_vale_il_comune_piu_piovoso_e_uno_ignoto_non_si_scarta() -> None:
    a, b = cd.Pioggia(5.0, 30.0), cd.Pioggia(50.0, 40.0)
    assert cd.del_piu_piovoso({"1": a, "2": b}) == b
    assert cd.del_piu_piovoso({"2": cd.Pioggia(9.0, 30.0), "1": a}) == a
    assert cd.del_piu_piovoso({"1": a, "2": cd.Pioggia(50.0, None)}) == cd.Pioggia()
    assert cd.del_piu_piovoso({}) == cd.Pioggia()


class _Radar:
    def __init__(self, cartella: Path) -> None:
        pass

    def oraria_corretta(
        self, punti: list[tuple[float, float]], inizio: datetime, fine: datetime
    ) -> dict[datetime, list[float | None]]:
        ore = int((fine - inizio) / timedelta(hours=1))
        return {
            inizio + timedelta(hours=h + 1): [4.0 if lon < 12 else 0.5 for lon, _ in punti]
            for h in range(ore)
        }


def test_le_piogge_dai_due_archivi(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RADAR_ARCHIVE__CARTELLA", str(tmp_path))
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_DIR", str(tmp_path / "corse"))
    cli.get_settings.cache_clear()
    monkeypatch.setattr(cli, "MergingArchive", _Radar)
    # Previsione delle 20 UTC del 23: la corsa è quella delle 06 UTC.
    corsa = datetime(2026, 12, 23, 6, tzinfo=UTC)
    punti = (("1", 11.5), ("2", 12.5), ("3", 13.5))
    comuni = [((F, D), _comune(i, lon, i == "3")) for i, lon in punti]
    r = cli.confronto.Raccolta(D, D, [_evento("1", 11.5)], _zone(avvisi={"3"}), [], [], comuni)
    # La prima ora del giorno, le 00 UTC del 26, è 66 ore dopo l'inizio della corsa.
    valori: list[float | None] = [50.0] * 66 + [1.0] * 24 + [50.0] * 6
    try:
        senza = cli.piogge(r)
        run_archive.write_run(
            tmp_path / "corse",
            "ecmwf_ifs025",
            corsa,
            start="2026-12-23T06:00",
            series={run_archive.nearest_node(lon, 46.5): valori for _, lon in punti},
            source="prova",
            retrieved_at=corsa,
        )
        con = cli.piogge(r)
        monkeypatch.setenv("RADAR_ARCHIVE__CARTELLA", "")
        cli.get_settings.cache_clear()
        assert set(cli.piogge(r).values()) == {cd.Pioggia()}
    finally:
        monkeypatch.undo()
        cli.get_settings.cache_clear()
    evento, zona = (F, D, "frana"), (F, D, 2)
    assert senza == {evento: cd.Pioggia(None, 96.0), zona: cd.Pioggia(None, 12.0)}
    assert con == {evento: cd.Pioggia(24.0, 96.0), zona: cd.Pioggia(24.0, 12.0)}


def test_il_nodo_piu_vicino_sta_nel_reticolo_archiviato() -> None:
    nodi = set(run_archive.grid_nodes())
    assert run_archive.nearest_node(11.36, 46.49) == (11.25, 46.5)
    assert all(run_archive.nearest_node(x, y) in nodi for x, y in ((6.7, 45.1), (18.5, 40.1)))


def test_un_ora_di_solo_radar_non_e_misurata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contro la convenzione vera di ``dpc_radar``: solo il campionamento è finto."""
    archivio = MergingArchive(tmp_path)
    senza_pluviometri = datetime(2026, 12, 26, 9, tzinfo=UTC)

    def campione(
        prodotto: str, istante: datetime, punti: list[tuple[float, float]]
    ) -> list[float | None]:
        if prodotto == "CUM3":
            return [None if istante == senza_pluviometri else 6.0] * len(punti)
        return [1.0] * len(punti)

    monkeypatch.setattr(archivio._archivio, "_sample", campione)
    ore = cd.ore_del_giorno(D)
    argomenti = ([(11.5, 46.5)], ore[0] - timedelta(hours=1), ore[-1])
    grezza, corretta = archivio.oraria(*argomenti), archivio.oraria_corretta(*argomenti)
    assert sorted(corretta) == ore
    assert [h.hour for h in ore if corretta[h] == [None]] == [7, 8, 9]
    assert grezza[senza_pluviometri] == [1.0]
    assert corretta[datetime(2026, 12, 26, 12, tzinfo=UTC)] == [2.0]
