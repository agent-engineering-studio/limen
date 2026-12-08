"""La parte «rarita» di ``limen measure-radar`` (#643, #345): il punteggio senza rarità.

Il punteggio ricomposto dai ``factors`` deve stare nella forchetta del motore
vero, col suolo asciutto e col suolo saturo.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from limen.cli import misura_radar_rarita as rarita
from limen.cli.misura_radar_rarita import Riga, conta, esito_evento, righe_rarita, senza_rarita
from limen.core.models.hazard import HazardType
from limen.core.models.risk import CellFeatureBundle, DynamicInputs, StaticFactors
from limen.core.scoring.flood import FloodScoringEngine
from limen.core.scoring.regional_thresholds import FloodThresholds, load_hazard_thresholds

_T = dt.datetime(2026, 11, 25, 6, tzinfo=dt.UTC)


def _soglie(senza: bool = False) -> FloodThresholds:
    t = load_hazard_thresholds(HazardType.FLOOD)
    assert isinstance(t, FloodThresholds)
    assert t.pluvial.observed is not None and t.pluvial.observed.rarity is not None
    if not senza:
        return t
    oss = t.pluvial.observed.model_copy(update={"rarity": None})
    return t.model_copy(update={"pluvial": t.pluvial.model_copy(update={"observed": oss})})


def _bundle(soil: float | None, imperv: float | None = None, **dyn: Any) -> CellFeatureBundle:
    return CellFeatureBundle(
        aoi_id="it-liguria",
        cell_id="c",
        static=StaticFactors(cell_id="c", flood_hazard_norm=0.8, imperviousness_norm=imperv),
        dynamic=DynamicInputs(valuation_time=_T, soil_moisture_0_7=soil, **dyn),
    )


def _riga(factors: dict[str, Any], istat: str = "010025", ore: int = 0) -> Riga:
    at = _T + dt.timedelta(hours=ore)
    return Riga(istat, at.date(), at, factors, None)


@pytest.mark.parametrize("mm", [25.0, 80.0, 140.0])
@pytest.mark.parametrize("soil", [0.0, 0.1, 0.35, None])
@pytest.mark.parametrize("imperv", [None, 0.6])
@pytest.mark.parametrize("anni", [3.0, 8.0, 30.0])
def test_la_forchetta_contiene_il_motore_senza_rarita(
    mm: float, soil: float | None, imperv: float | None, anni: float
) -> None:
    pioggia = {"flood_forecast_rain_72h_mm": 20.0, "flood_rain_observed_mm": mm}
    b = _bundle(soil, imperv, flood_rain_observed_years=anni, **pioggia)
    con = FloodScoringEngine(_soglie()).score(b)
    vero = FloodScoringEngine(_soglie(senza=True)).score(b)
    f = senza_rarita(con.breakdown.factors_payload(), imperv, _soglie())
    if f is None:
        assert vero.score == pytest.approx(con.score)
    else:
        assert f.asciutto - 1e-9 <= vero.score <= f.saturo + 1e-9
        assert f.saturo <= con.score + 1e-9


def test_senza_l_osservata_rara_la_riga_non_cambia() -> None:
    b = _bundle(0.35, flood_forecast_rain_72h_mm=200.0, flood_rain_observed_years=3.0)
    con = FloodScoringEngine(_soglie()).score(b)
    assert senza_rarita(con.breakdown.factors_payload(), None, _soglie()) is None
    poca = _bundle(0.35, flood_forecast_rain_72h_mm=200.0)
    fattori = FloodScoringEngine(_soglie()).score(poca).breakdown.factors_payload()
    assert senza_rarita(fattori, None, _soglie()) is None


def test_spenta_nello_yaml_non_c_e_niente_da_togliere() -> None:
    b = _bundle(0.35, flood_rain_observed_mm=5.0, flood_rain_observed_years=40.0)
    fattori = FloodScoringEngine(_soglie()).score(b).breakdown.factors_payload()
    assert senza_rarita(fattori, None, _soglie()) is not None
    assert senza_rarita(fattori, None, _soglie(senza=True)) is None


def test_un_comune_giorno_scende_solo_se_tutte_le_sue_righe_scendono() -> None:
    t = _soglie()
    rara = FloodScoringEngine(t).score(
        _bundle(0.35, flood_rain_observed_mm=5.0, flood_rain_observed_years=40.0)
    )
    assert rara.level.value in {"Moderate", "High", "VeryHigh"}
    piena = FloodScoringEngine(t).score(_bundle(0.35, flood_forecast_rain_72h_mm=400.0))
    assert piena.level.value in {"Moderate", "High", "VeryHigh"}
    f_rara, f_piena = rara.breakdown.factors_payload(), piena.breakdown.factors_payload()

    solo_rara = conta([_riga(f_rara)], t)
    assert (solo_rara.comuni_giorno, solo_rara.scendono_di_sicuro) == (1, 1)
    assert solo_rara.scendono_al_piu == 1 and solo_rara.righe_decise == 1

    insieme = conta([_riga(f_rara), _riga(f_piena, ore=3)], t)
    assert (insieme.comuni_giorno, insieme.scendono_di_sicuro, insieme.scendono_al_piu) == (
        1,
        0,
        0,
    )
    due = conta([_riga(f_rara), _riga(f_piena, istat="010026")], t)
    assert (due.comuni_giorno, due.scendono_di_sicuro) == (2, 1)


def test_l_evento_guarda_lo_sweep_nelle_ore_prima_sul_suo_comune() -> None:
    t = _soglie()
    rara = FloodScoringEngine(t).score(
        _bundle(0.35, flood_rain_observed_mm=5.0, flood_rain_observed_years=40.0)
    )
    righe = [_riga(rara.breakdown.factors_payload())]
    evento = _T + dt.timedelta(hours=2)
    e = esito_evento("e", evento, ["010025"], righe, t)
    assert (e.sopra, e.solo_rarita_di_sicuro, e.solo_rarita_al_piu) == (True, True, True)
    altrove = esito_evento("e", evento, ["099001"], righe, t)
    assert not altrove.sopra and not altrove.solo_rarita_al_piu
    troppo_dopo = esito_evento(
        "e", _T + dt.timedelta(hours=rarita.ORE_PRIMA + 1), ["010025"], righe, t
    )
    assert not troppo_dopo.sopra
    prima_della_riga = esito_evento("e", _T - dt.timedelta(minutes=1), ["010025"], righe, t)
    assert not prima_della_riga.sopra


def test_il_report_dice_che_il_carico_previsionale_non_la_vede() -> None:
    conto = rarita.Conto(
        comuni_giorno=4, scendono_di_sicuro=1, scendono_al_piu=2, righe=9, righe_decise=3
    )
    esiti = [rarita.EsitoEvento("ev-1", _T, True, False, True)]
    testo = "\n".join(
        righe_rarita(conto, esiti, 100, dt.date(2026, 11, 19), dt.date(2026, 11, 28), accesa=True)
    )
    assert "non agisce per costruzione" in testo
    assert "| ≥ Moderato con la rarità | 4 | 0.40 % |" in testo
    assert "| ev-1 | 25/11 06:00 | sì | forse |" in testo
    spenta = "\n".join(
        righe_rarita(conto, [], 100, dt.date(2026, 11, 19), dt.date(2026, 11, 28), accesa=False)
    )
    assert "è spenta" in spenta and "Nessun evento" in spenta
