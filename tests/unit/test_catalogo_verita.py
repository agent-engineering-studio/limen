"""Il catalogo degli eventi veri (#825): doppioni, episodi, periodi, impronta."""

from __future__ import annotations

import gzip
from datetime import UTC, date, datetime, timedelta

import pytest

from limen.cli.catalogo_verita import corpo_report, csv_gz
from limen.core import catalogo_verita as cv
from limen.core.models.hazard import HazardType

CFG = cv.configurazione()
T0 = datetime(2022, 10, 1, 12, tzinfo=UTC)


def _s(
    fonte: str,
    ore: float,
    istat: str = "010025",
    *,
    hazard: HazardType = HazardType.LANDSLIDE,
    regione: str = "it-liguria",
    p_ora: str | None = "T3",
    p_luogo: str | None = "P10",
    chiave: str | None = None,
) -> cv.Segnalazione:
    return cv.Segnalazione(
        hazard=hazard,
        fonte=fonte,
        chiave=chiave or f"{fonte}-{ore}-{istat}",
        quando=T0 + timedelta(hours=ore),
        istat=istat,
        regione=regione,
        precisione_ora=p_ora,
        precisione_luogo=p_luogo,
    )


def test_la_configurazione_versionata_si_carica() -> None:
    assert set(CFG.periodi) == set(HazardType)
    assert CFG.doppione_ore > 0 and CFG.episodio_ore > 0
    for fonte in CFG.fonti.values():
        assert fonte.licenza


def test_periodi_sovrapposti_non_si_caricano() -> None:
    testo = """
doppione_ore: 24
episodio_ore: 48
episodi_obiettivo: 300
ai_max_shift_hours: 72
precisione_ora: [T1]
precisione_luogo: [P1]
fonti: {}
periodi:
  landslide:
    calibrazione: ["2020-01-01", "2022-12-31"]
    prova: ["2022-06-01", "2024-12-31"]
    esercizio: ["2026-01-01", "2026-12-31"]
"""
    with pytest.raises(ValueError, match="sovrappone"):
        cv.leggi_configurazione(testo)


def test_la_stessa_frana_in_due_cataloghi_e_un_evento_solo_e_resta_la_piu_precisa() -> None:
    righe = [
        _s("franeitalia", 0, p_ora="T3", p_luogo="P10"),
        _s("NR", 5, p_ora="T1", p_luogo="P1"),
        _s("stampa", 30),  # oltre le 24 h dalla prima: un altro evento
        _s("NR", 2, istat="010026"),  # un altro comune
    ]
    eventi = cv.deduplica(righe, CFG)
    assert len(eventi) == 3
    fuso = next(e for e in eventi if e.segnalazioni == 2)
    assert fuso.fonte == "NR" and fuso.precisione_ora == "T1"
    assert fuso.fonti == ("NR", "franeitalia")
    assert fuso.quando == T0 + timedelta(hours=5)


def test_l_ordine_di_arrivo_non_cambia_il_catalogo() -> None:
    righe = [_s("franeitalia", 0), _s("NR", 3), _s("IR", 3, chiave="b"), _s("IR", 3, chiave="a")]
    avanti = cv.episodi(cv.deduplica(righe, CFG), CFG)
    indietro = cv.episodi(cv.deduplica(list(reversed(righe)), CFG), CFG)
    assert avanti == indietro
    assert cv.impronta(avanti, CFG) == cv.impronta(indietro, CFG)
    assert csv_gz(avanti) == csv_gz(indietro)


def test_un_episodio_raccoglie_la_perturbazione_di_una_regione() -> None:
    righe = [
        _s("NR", 0, "010025"),
        _s("NR", 40, "010026"),  # 40 h dopo: stessa perturbazione
        _s("NR", 200, "010027"),  # una settimana dopo: un'altra
        _s("NR", 10, "015146", regione="it-lombardia"),  # altra regione, altro episodio
    ]
    eventi = cv.episodi(cv.deduplica(righe, CFG), CFG)
    episodi = {e.episodio for e in eventi}
    assert len(episodi) == 3
    liguria = [e for e in eventi if e.regione == "it-liguria"]
    assert liguria[0].episodio == liguria[1].episodio != liguria[2].episodio


def test_un_episodio_a_cavallo_dei_periodi_e_escluso() -> None:
    fine_cal = CFG.periodi[HazardType.LANDSLIDE]["calibrazione"][1]
    assert cv.periodo_di(HazardType.LANDSLIDE, fine_cal, fine_cal, CFG) == "calibrazione"
    dopo = fine_cal + timedelta(days=3)
    assert cv.periodo_di(HazardType.LANDSLIDE, dopo, dopo, CFG) == "escluso"
    inizio_prova = CFG.periodi[HazardType.LANDSLIDE]["prova"][0]
    assert cv.periodo_di(HazardType.LANDSLIDE, fine_cal, inizio_prova, CFG) == "escluso"
    assert cv.periodo_di(HazardType.LANDSLIDE, date(2022, 5, 1), date(2022, 5, 2), CFG) == "prova"


def test_i_conteggi_dicono_doppioni_conferme_e_precisione() -> None:
    righe = [_s("franeitalia", 0), _s("NR", 1), _s("NR", 500, "010026")]
    eventi = cv.episodi(cv.deduplica(righe, CFG), CFG)
    c = cv.conteggi(righe, eventi, HazardType.LANDSLIDE)
    assert (c.segnalazioni, c.eventi, c.doppioni_tolti, c.confermati_da_piu_fonti) == (3, 2, 1, 1)
    assert c.episodi == {"prova": 2}
    assert c.per_fonte == {"NR": 2, "franeitalia": 1}
    assert c.precisione_al_90_in_prova is not None and c.precisione_al_90_in_prova > 0.2
    vuoto = cv.conteggi(righe, eventi, HazardType.FLOOD)
    assert vuoto.eventi == 0 and vuoto.precisione_al_90_in_prova is None


def test_wilson_si_stringe_col_campione() -> None:
    larga = cv.wilson_mezza_ampiezza(0.9, 30)
    stretta = cv.wilson_mezza_ampiezza(0.9, 300)
    assert larga is not None and stretta is not None
    assert stretta < larga
    assert stretta == pytest.approx(0.034, abs=0.002)
    assert cv.wilson_mezza_ampiezza(0.9, 0) is None


def test_il_csv_si_rilegge_e_il_report_dice_quanti_episodi_mancano() -> None:
    righe = [_s("NR", 0), _s("NR", 500, "010026")]
    eventi = cv.episodi(cv.deduplica(righe, CFG), CFG)
    testo = gzip.decompress(csv_gz(eventi)).decode("utf-8").splitlines()
    assert testo[0].startswith("hazard,quando,istat")
    assert len(testo) == 3
    tutti = [cv.conteggi(righe, eventi, h) for h in HazardType]
    report = corpo_report(tutti, CFG, firma="abc", fuori={"landslide:NR": 2})
    assert f"mancano {CFG.episodi_obiettivo - 2}" in report
    assert "landslide:NR 2" in report
