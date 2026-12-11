"""La tile della rarità della pioggia legge il numero che il motore scrive (#848).

`rain_rarity_at` (migrazione 136, riscritta più leggera dalla 138) non
ricalcola niente: legge dal breakdown dell'alluvione la chiave che
`FloodBreakdown.factors_payload` scrive. Se una delle due cambia nome, la
mappa diventa tutta «non misurata» senza un errore.
"""

from __future__ import annotations

from pathlib import Path

from limen.core.models.risk import FloodBreakdown

_MIGRAZIONE = (
    Path(__file__).parents[2] / "src/limen/data/migrations/138_national_overlay_perf.sql"
).read_text()


def _breakdown(anni: float | None) -> FloodBreakdown:
    return FloodBreakdown(
        susceptibility=0.5,
        pluvial=0.2,
        fluvial=0.0,
        rain_observed_mm=60.0 if anni is not None else None,
        rain_observed_years=anni,
    )


def test_la_chiave_letta_dalla_tile_e_quella_scritta_dal_motore() -> None:
    assert _breakdown(12.5).factors_payload()["rain_observed_years"] == 12.5
    assert "lr.factors -> 'rain_observed_years'" in _MIGRAZIONE


def test_senza_tempo_di_ritorno_la_chiave_manca_e_la_cella_e_non_misurata() -> None:
    # Spento il blocco `rarity`, o senza fotogramma, la chiave non c'è: la
    # tile la legge NULL e mette `measured = false`, mai un «ordinaria».
    assert "rain_observed_years" not in _breakdown(None).factors_payload()
    assert "q.anni IS NOT NULL AS measured" in _MIGRAZIONE


def test_solo_il_pericolo_alluvione_e_con_i_diritti_delle_altre_tile() -> None:
    assert "lr.hazard_type = 'flood'::hazard_type" in _MIGRAZIONE
    assert "SECURITY DEFINER" in _MIGRAZIONE
    assert "SET search_path = public, pg_temp" in _MIGRAZIONE


def test_la_tile_non_porta_l_identificativo_della_cella() -> None:
    # ~metà del peso di una tile z8 (138): la SPA colora su `years`/`measured`
    # e il clic sulla cella passa dal livello del rischio.
    corpo = _MIGRAZIONE[_MIGRAZIONE.index("FUNCTION public.rain_rarity_at(") :]
    corpo = corpo[: corpo.index("$function$;")]
    assert "AS cell_id" not in corpo
    assert "ORDER BY" not in corpo
