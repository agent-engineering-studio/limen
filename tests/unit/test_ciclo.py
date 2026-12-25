"""Quando i dati sono pronti da pubblicare (`limen cycle`)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from limen.core.ciclo import CorsaPrevisione, StatoCiclo, carica_limiti, valuta

ADESSO = datetime(2026, 12, 26, 9, 0, tzinfo=UTC)
REGIONI = ["it-puglia", "it-veneto"]
PERICOLI = ["landslide", "flood"]
ORE = (24, 48, 72)


def _stato(**cambi: Any) -> StatoCiclo:
    fresca = ADESSO - timedelta(minutes=40)
    completa = CorsaPrevisione(
        finita=ADESSO - timedelta(hours=1), regioni={h: frozenset(REGIONI) for h in ORE}
    )
    base: dict[str, Any] = {
        "regioni": REGIONI,
        "pericoli": PERICOLI,
        "scadenze": ORE,
        "valutate": {(a, p): fresca for a in REGIONI for p in PERICOLI},
        "quote": {(a, p): 1.0 for a in REGIONI for p in PERICOLI},
        "comuni_indietro": [],
        "allerte": {(p, h): fresca for p in PERICOLI for h in (0, *ORE)},
        "previsioni": dict.fromkeys(PERICOLI, completa),
        "battito": ADESSO - timedelta(seconds=50),
        "fwi_ultimo": date(2026, 12, 25),
        "adesso": ADESSO,
        "limiti": carica_limiti(),
    }
    return valuta(**{**base, **cambi})


def test_tutto_fresco_e_pronto() -> None:
    stato = _stato()

    assert stato.pronto and stato.worker_vivo
    assert stato.fwi_fermo_giorni == 1
    assert stato.come_json()["pronto"] is True


def test_una_regione_vecchia_o_mai_valutata_si_nomina() -> None:
    fresca = ADESSO - timedelta(minutes=40)
    valutate = {
        ("it-puglia", "landslide"): fresca,
        ("it-veneto", "landslide"): ADESSO - timedelta(hours=3),
        ("it-puglia", "flood"): fresca,
    }

    stato = _stato(valutate=valutate)

    assert not stato.pronto
    assert stato.punteggi_vecchi == (("it-veneto", "landslide"), ("it-veneto", "flood"))


def test_il_worker_vivo_non_basta() -> None:
    stato = _stato(valutate={})

    assert stato.worker_vivo and not stato.pronto
    assert len(stato.punteggi_vecchi) == 4


@pytest.mark.parametrize(
    "corsa",
    [
        CorsaPrevisione(ADESSO - timedelta(hours=9), {h: frozenset(REGIONI) for h in ORE}),
        CorsaPrevisione(ADESSO, {24: frozenset(REGIONI), 48: frozenset(REGIONI)}),
        CorsaPrevisione(ADESSO, {h: frozenset(["it-puglia"]) for h in ORE}),
    ],
    ids=["vecchia", "manca una scadenza", "manca una regione"],
)
def test_una_previsione_vecchia_o_parziale_non_e_pronta(corsa: CorsaPrevisione) -> None:
    completa = CorsaPrevisione(ADESSO, {h: frozenset(REGIONI) for h in ORE})

    stato = _stato(previsioni={"landslide": completa, "flood": corsa})

    assert stato.previsioni_vecchie == ("flood",)
    assert not stato.pronto


def test_una_regione_senza_meteo_non_e_pronta() -> None:
    quote = {(a, p): 1.0 for a in REGIONI for p in PERICOLI}
    quote["it-puglia", "flood"] = 0.2
    del quote["it-veneto", "flood"]

    stato = _stato(quote=quote)

    assert stato.non_misurati == (("it-puglia", "flood"), ("it-veneto", "flood"))
    assert not stato.pronto


def test_le_quote_si_possono_saltare_solo_se_i_punteggi_sono_vecchi() -> None:
    assert not _stato(quote=None, valutate={}).pronto
    with pytest.raises(ValueError, match="quota"):
        _stato(quote=None)


def test_i_comuni_rimasti_al_giro_prima_non_sono_pronti() -> None:
    stato = _stato(comuni_indietro=[("it-veneto", "flood"), ("it-altrove", "flood")])

    assert stato.comuni_indietro == (("it-veneto", "flood"),)
    assert not stato.pronto


def test_le_allerte_per_comune_ferme_si_vedono() -> None:
    fresca, ferma = ADESSO - timedelta(minutes=40), ADESSO - timedelta(hours=20)
    allerte = {(p, h): fresca for p in PERICOLI for h in (0, *ORE)}
    allerte["landslide", 0] = ferma
    allerte["flood", 72] = ferma

    stato = _stato(allerte=allerte)

    assert stato.allerte_vecchie == ("landslide",)
    assert stato.previsioni_vecchie == ("flood",)
    assert not stato.pronto


def test_senza_battito_il_worker_e_spento() -> None:
    assert not _stato(battito=None).worker_vivo
    assert not _stato(battito=ADESSO - timedelta(minutes=10)).worker_vivo


def test_senza_regioni_non_si_dichiara_pronto() -> None:
    with pytest.raises(ValueError, match="nessuna regione"):
        _stato(regioni=[])
