"""Il protocollo del benchmark (#826): soglia dalla calibrazione, misura in prova, intervalli."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from limen.cli import backtest as bt
from limen.cli import benchmark as cli
from limen.core import benchmark as bm
from limen.core.catalogo_verita import configurazione
from limen.core.models.hazard import HazardType

P = bm.protocollo()
CAL = [date(2019, 1, 1) + timedelta(days=i) for i in range(20)]
PROVA = [date(2021, 1, 1) + timedelta(days=i) for i in range(20)]


def _ev(
    istat: str, giorno: date, episodio: str = "e1", regione: str = "it-liguria"
) -> bm.EventoVero:
    return bm.EventoVero(istat, giorno, episodio, regione, "inverno")


def _serie(valori: dict[str, dict[date, float | None]]) -> bm.Serie:
    return valori


def test_il_protocollo_versionato_si_carica() -> None:
    assert P.carico_massimo == 0.10
    assert P.finestra_giorni == 3
    assert 0 in P.anticipi_giorni


def test_carico_e_obiettivo_sono_quelli_dello_yaml_delle_frane() -> None:
    from limen.core.scoring.regional_thresholds import load_regional_thresholds

    comuni = load_regional_thresholds().calibration.backtest.comuni
    assert comuni is not None
    assert (P.carico_massimo, P.obiettivo) == (comuni.carico_massimo, comuni.obiettivo)
    assert P.finestra_giorni * 24 == comuni.finestra_ore


def test_i_giorni_tagliati_dalla_finestra_restano_fuori() -> None:
    ore = [datetime(2021, 1, 1, 0, tzinfo=UTC) + timedelta(hours=h) for h in range(48)]
    serie = bm.serie_da_orario({"A": [0.1] * 48}, ore)
    # UTC 00 = 01 italiane: il 1° gennaio non ha la mezzanotte, il 3 non ha le 23.
    assert list(serie["A"]) == [date(2021, 1, 2)]


def test_un_evento_d_inizio_prova_vede_le_allerte_della_calibrazione() -> None:
    d = PROVA[0]
    serie = _serie({"A": {d - timedelta(days=1): 0.9, d: 0.1}})
    v = bm.valuta(serie, [_ev("A", d), _ev("Z", d)], 0.5, PROVA, 3)
    assert [(e.esito, e.anticipo) for e in v.esiti] == [("colto", 1)]
    # Il giorno di calibrazione non entra nel carico; l'evento di Z non è nelle serie.
    assert (v.comuni_giorno, v.in_allerta, v.fuori_serie) == (1, 0, 1)


def test_la_soglia_viene_solo_dalla_calibrazione() -> None:
    cal = {g: i / 20 for i, g in enumerate(CAL)}
    prima = _serie({"A": {**cal, **dict.fromkeys(PROVA, 0.1)}})
    dopo = _serie({"A": {**cal, **dict.fromkeys(PROVA, 0.99)}})
    assert bm.soglia_calibrata(prima, CAL, 0.1) == bm.soglia_calibrata(dopo, CAL, 0.1)
    b = bm.soglia_calibrata(prima, CAL, 0.1)
    assert b is not None
    assert sum(v >= b.cutoff for v in cal.values()) <= 2


def test_il_carico_e_stretto_e_i_non_misurati_restano_fuori() -> None:
    # 15 comuni-giorno misurati al 10 %: 1,5. `round` ne accendeva 2 (13 %),
    # floor 1. I tre senza punteggio non entrano nel denominatore.
    giorni = CAL[:18]
    valori = {g: (None if i < 3 else i / 100) for i, g in enumerate(giorni)}
    b = bm.soglia_calibrata(_serie({"A": valori}), giorni, 0.1)
    assert b is not None
    assert (b.n, b.budget, b.fired, b.excluded, b.unit) == (15, 1, 1, 3, "comune-giorno")
    assert b.cutoff == 0.17
    lettura = bm.leggi("V1", _serie({"A": valori}), [], giorni, PROVA, 0.35, P)
    assert lettura.budget == b and lettura.carico_in_calibrazione == 1 / 15


def test_senza_calibrazione_la_soglia_non_si_sceglie_in_prova() -> None:
    serie = _serie({"A": dict.fromkeys(PROVA, 0.5)})
    lettura = bm.leggi("V1", serie, [_ev("A", PROVA[5])], [], PROVA, 0.35, P)
    assert lettura.soglia_calibrata is None and lettura.a_carico is None
    assert "leakage" in lettura.note[0]
    assert lettura.pubblica.colti == 1


def test_colto_mancato_e_non_verificabile() -> None:
    d = PROVA[10]
    serie = _serie(
        {
            "A": {d - timedelta(days=2): 0.6, d: 0.1},
            "B": {d: 0.1, d - timedelta(days=1): 0.2},
            "C": {d: None, d - timedelta(days=1): None},
        }
    )
    v = bm.valuta(serie, [_ev("A", d), _ev("B", d), _ev("C", d)], 0.5, PROVA, 3)
    esiti = {e.evento.istat: (e.esito, e.anticipo) for e in v.esiti}
    assert esiti == {"A": ("colto", 2), "B": ("mancato", None), "C": ("non_verificabile", None)}
    assert v.recall == 0.5
    # Il non misurato esce dal carico: 4 comuni-giorno misurati, 1 acceso.
    assert (v.comuni_giorno, v.in_allerta) == (4, 1)
    assert v.colti_con_anticipo(2) == 1 and v.colti_con_anticipo(3) == 0


def test_un_allerta_seguita_da_un_evento_escluso_non_e_falso_allarme() -> None:
    d = PROVA[10]
    serie = _serie({"A": {d: 0.9}, "B": {d: 0.9}})
    escluso = _ev("B", d + timedelta(days=1), episodio="x")
    v = bm.valuta(serie, [], 0.5, PROVA, 3, tutti=[escluso])
    assert (v.in_allerta, v.falsi_allarmi) == (2, 1)


def test_pr_auc() -> None:
    assert bm.pr_auc([True, False, False], [0.9, 0.1, 0.2]) == pytest.approx(1.0)
    assert bm.pr_auc([False, True], [0.9, 0.1]) == pytest.approx(0.5)
    assert bm.pr_auc([False], [0.3]) is None


def _esiti(colti: list[bool]) -> tuple[bm.EsitoEvento, ...]:
    return tuple(
        bm.EsitoEvento(
            _ev(f"{i:06d}", PROVA[0], episodio=f"ep{i // 2}"),
            "colto" if c else "mancato",
            1 if c else None,
        )
        for i, c in enumerate(colti)
    )


def test_il_bootstrap_per_episodio_ha_seme_fisso() -> None:
    esiti = _esiti([True, True, False, True, True, False, True, True])
    a = bm.recall_a_cluster(esiti, P)
    b = bm.recall_a_cluster(esiti, P)
    assert a == b
    assert a.stima == pytest.approx(0.75)
    assert a.basso is not None and a.alto is not None and a.basso < 0.75 < a.alto


def test_lo_stesso_motore_contro_se_stesso_non_differisce() -> None:
    esiti = _esiti([True, False, True, True])
    diff = bm.differenza_appaiata(esiti, esiti, P)
    assert (diff.stima, diff.basso, diff.alto) == (0.0, 0.0, 0.0)
    assert bm.non_regredisce(diff, 0.08, P) is True
    assert bm.non_regredisce(diff, 0.2, P) is False
    peggio = bm.differenza_appaiata(esiti, _esiti([False, False, False, False]), P)
    assert peggio.stima == pytest.approx(-0.75)
    assert bm.non_regredisce(peggio, 0.08, P) is False


def test_la_serie_si_rilegge_e_ha_sempre_gli_stessi_byte() -> None:
    serie = _serie({"B": {PROVA[1]: None, PROVA[0]: 0.25}, "A": {PROVA[0]: 0.5}})
    dati = bm.serie_csv_gz("landslide", "V1", serie)
    assert dati == bm.serie_csv_gz("landslide", "V1", dict(reversed(list(serie.items()))))
    letta = bm.leggi_serie_csv_gz(dati)
    assert letta == {
        ("landslide", "V1"): {"A": {PROVA[0]: 0.5}, "B": {PROVA[0]: 0.25, PROVA[1]: None}}
    }


def test_il_giorno_e_quello_italiano() -> None:
    ore = [datetime(2020, 12, 31, 23, tzinfo=UTC) + timedelta(hours=h) for h in range(24)]
    serie = bm.serie_da_orario({"A": [0.2] * 23 + [0.7]}, ore)
    # Dalla mezzanotte italiana alle 23 italiane: il 1° gennaio, intero.
    assert serie == {"A": {date(2021, 1, 1): 0.7}}


def test_le_serie_di_piu_aoi_si_uniscono_e_i_conflitti_fermano() -> None:
    a = {("landslide", "V1"): {"A": {PROVA[0]: 0.5}}}
    b = {("landslide", "V1"): {"B": {PROVA[0]: 0.1}}, ("landslide", "var"): {"A": {PROVA[0]: 0.4}}}
    unite = cli.unisci_serie([a, b], HazardType.LANDSLIDE)
    assert set(unite) == {"V1", "var"} and set(unite["V1"]) == {"A", "B"}
    with pytest.raises(ValueError, match="due valori"):
        cli.unisci_serie([a, {("landslide", "V1"): {"A": {PROVA[0]: 0.6}}}], HazardType.LANDSLIDE)
    with pytest.raises(ValueError, match="flood"):
        cli.unisci_serie([{("flood", "V1"): {}}], HazardType.LANDSLIDE)


def test_i_giorni_si_dividono_coi_periodi_del_catalogo() -> None:
    cfg = configurazione()
    serie = {"V1": {"A": {date(2019, 6, 1): 0.1, date(2021, 6, 1): 0.2, date(2025, 6, 1): 0.3}}}
    cal, prova = cli.giorni_dei_periodi(serie, HazardType.LANDSLIDE, cfg)
    assert cal == [date(2019, 6, 1)] and prova == [date(2021, 6, 1)]


def test_la_soglia_pubblica_e_moderato_nello_yaml() -> None:
    assert cli.soglia_pubblica(HazardType.LANDSLIDE) == 0.35


def test_il_report_dice_protocollo_e_confronto() -> None:
    cal = {g: i / 20 for i, g in enumerate(CAL)}
    d = PROVA[10]
    serie = _serie({"A": {**cal, d: 0.99}})
    eventi = [_ev("A", d)]
    letture = [bm.leggi(m, serie, eventi, CAL, PROVA, 0.35, P) for m in ("V1", "var")]
    champion, sfidante = letture[0].a_carico, letture[1].a_carico
    assert champion is not None and sfidante is not None
    diff = bm.differenza_appaiata(champion.esiti, sfidante.esiti, P)
    testo = cli.corpo_report(
        HazardType.LANDSLIDE,
        letture,
        {"var": (diff, True)},
        P,
        champion="V1",
        catalogo="abc",
        calibrazione=CAL,
        prova=PROVA,
    )
    assert "V1 (champion)" in testo and "var (sfidante)" in testo
    assert "non promuove" in testo
    assert "| var |" in testo


def test_il_backtest_scrive_la_serie(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bt, "REPORTS_DIR", tmp_path)
    ore = [datetime(2020, 12, 31, 23, tzinfo=UTC) + timedelta(hours=h) for h in range(24)]
    out = bt.scrivi_serie(
        "it-liguria", ore[0], ore[-1], "cancello 0.3", {"010025": [0.1] * 23 + [0.4]}, ore
    )
    assert out.name == "serie_landslide_it-liguria_2020-12-31_2021-01-01_cancello_0.3.csv.gz"
    letta = bm.leggi_serie_csv_gz(out.read_bytes())
    assert letta == {("landslide", "cancello 0.3"): {"010025": {date(2021, 1, 1): 0.4}}}


def test_le_serie_si_trovano_nelle_cartelle_dei_tentativi(tmp_path: Path) -> None:
    # Prima della migrazione 108 una corsa scriveva in `<id>/`, dopo in
    # `<id>/<tentativo>/`: il benchmark del programma le deve vedere tutte.
    for parte in ("28", "31/1", "32/2"):
        cartella = tmp_path / parte
        cartella.mkdir(parents=True)
        (cartella / f"serie_landslide_{parte.replace('/', '-')}_V1-era5.csv.gz").touch()
    (tmp_path / "31" / "1" / "serie_landslide_x_V1.csv.gz").touch()
    trovati = cli.file_delle_serie(f"{tmp_path}/**/serie_landslide_*_V1-era5.csv.gz")
    assert [p.parent.relative_to(tmp_path).as_posix() for p in trovati] == ["28", "31/1", "32/2"]


def test_il_glob_di_prima_non_vede_i_tentativi(tmp_path: Path) -> None:
    (tmp_path / "31" / "1").mkdir(parents=True)
    (tmp_path / "31" / "1" / "serie_landslide_a_V1-era5.csv.gz").touch()
    with pytest.raises(FileNotFoundError):
        cli.file_delle_serie(f"{tmp_path}/*/serie_landslide_*_V1-era5.csv.gz")


def test_un_colto_solo_il_giorno_d_non_dimostra_anticipo() -> None:
    """limen-core#63: l'evento ha il giorno e non l'ora, e l'allerta del giorno
    D può essere arrivata dopo. È colto, incerto, e l'obiettivo non lo conta."""
    a, b = PROVA[5], PROVA[10]
    giorni = CAL + PROVA
    serie = _serie(
        {
            "A": {g: (0.9 if g == a else 0.1) for g in giorni},
            "B": {g: (0.9 if g == b - timedelta(days=1) else 0.1) for g in giorni},
        }
    )
    eventi = [_ev("A", a, "e1"), _ev("B", b, "e2")]
    lt = bm.leggi("V1", serie, eventi, CAL, PROVA, 0.5, P)
    v = lt.pubblica
    assert (v.colti, v.colti_certi, v.colti_incerti) == (2, 1, 1)
    assert lt.recall_pubblica.stima == 1.0
    assert lt.recall_certa_pubblica.stima == 0.5
    testo = cli.corpo_report(
        HazardType.LANDSLIDE,
        [lt],
        {},
        P,
        champion="V1",
        catalogo="x",
        calibrazione=CAL,
        prova=PROVA,
    )
    assert "recall con anticipo dimostrato 50.0%" in testo
    assert "obiettivo non raggiunto (90%)" in testo
    assert "1 colti solo il giorno stesso" in testo


def test_senza_giorni_misurati_prima_di_d_l_anticipo_non_si_giudica() -> None:
    """Un evento con D-3 … D-1 non misurati non poteva dimostrare anticipo:
    resta fuori dal denominatore della recall certa, non vi entra da mancato."""
    a, b = PROVA[5], PROVA[10]
    giorni = CAL + PROVA
    serie = _serie(
        {
            "A": {g: (None if a - timedelta(days=3) <= g < a else 0.1) for g in giorni},
            "B": {g: (0.9 if g == b - timedelta(days=1) else 0.1) for g in giorni},
        }
    )
    lt = bm.leggi("V1", serie, [_ev("A", a, "e1"), _ev("B", b, "e2")], CAL, PROVA, 0.5, P)
    assert (lt.pubblica.verificabili, lt.pubblica.verificabili_certi) == (2, 1)
    assert lt.recall_certa_pubblica.stima == 1.0


def test_le_ore_non_misurate_non_entrano_nel_massimo() -> None:
    ore = [datetime(2020, 12, 31, 23, tzinfo=UTC) + timedelta(hours=h) for h in range(24)]
    serie = bm.serie_da_orario(
        {"A": [math.nan] * 23 + [0.4], "B": [math.nan] * 24, "C": [0.9] + [math.nan] * 23}, ore
    )
    assert serie == {
        "A": {date(2021, 1, 1): 0.4},
        "B": {date(2021, 1, 1): None},
        "C": {date(2021, 1, 1): 0.9},
    }


def _lettura_con(colti_prima: dict[str, bool], regione: str = "it-liguria") -> bm.Lettura:
    """Una lettura con un evento per comune, colto un giorno prima oppure mancato."""
    giorni = CAL + PROVA
    d = PROVA[10]
    serie = _serie(
        {
            c: {
                g: (
                    0.9
                    if colto and g == d - timedelta(days=1)
                    else (g.day % 10) / 20
                    if g in CAL
                    else 0.1
                )
                for g in giorni
            }
            for c, colto in colti_prima.items()
        }
    )
    eventi = [_ev(c, d, f"ep{i}", regione) for i, c in enumerate(colti_prima)]
    return bm.leggi("m", serie, eventi, CAL, PROVA, 0.5, P)


def test_il_gate_dice_indeterminato_con_poco_campione() -> None:
    base = _lettura_con({"A": False, "B": True})
    sf = _lettura_con({"A": True, "B": True})
    assert base.a_carico is not None and sf.a_carico is not None
    diff = bm.differenza_appaiata(base.a_carico.esiti, sf.a_carico.esiti, P)
    g = bm.gate(base, sf, diff, P.model_copy(update={"min_improvement": 0.0}))
    assert g.checks["sample"] is None
    assert g.outcome == "INDETERMINATE"
    assert "sample" in g.reasons


def test_il_gate_senza_misura_non_e_mai_go() -> None:
    v = bm.GateVerdict({"a": True, "b": None})
    assert v.outcome == "INDETERMINATE"
    assert bm.GateVerdict({"a": True, "b": None, "c": False}).outcome == "NO_GO"
    assert bm.GateVerdict({"a": True}).outcome == "GO"


def test_il_gate_passa_con_campione_guadagno_e_regioni() -> None:
    p = P.model_copy(update={"min_events": 2, "min_episodes": 2, "min_subgroup_events": 2})
    comuni = [f"{i:06d}" for i in range(4)]
    base = _lettura_con({c: i < 2 for i, c in enumerate(comuni)})
    sf = _lettura_con(dict.fromkeys(comuni, True))
    assert base.a_carico is not None and sf.a_carico is not None
    diff = bm.differenza_appaiata(base.a_carico.esiti, sf.a_carico.esiti, p)
    g = bm.gate(base, sf, diff, p)
    assert g.checks["improvement"] is True and g.checks["subgroups"] is True
    assert g.checks["sample"] is True
