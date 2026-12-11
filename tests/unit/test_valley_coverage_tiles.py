"""Le tile della quota sul fondo valle e della copertura dei dati (#848).

`valley_height_at` e `data_coverage_at` (migrazione 137, riscritte più leggere
dalla 138) non ricalcolano
niente: leggono colonne di `cell_static_factors`. La copertura conta le stesse
colonne della copertura per comune di `/api/layers/coverage?istat=`: se il
catalogo cambia, la tile conterebbe un altro insieme senza un errore.
"""

from __future__ import annotations

import re
from pathlib import Path

from limen.config.catalogo_dati import carica_catalogo
from limen.data.repos.copertura_repo import comune_layers

_MIGRAZIONE = (
    Path(__file__).parents[2] / "src/limen/data/migrations/138_national_overlay_perf.sql"
).read_text()


def _corpo(funzione: str) -> str:
    inizio = _MIGRAZIONE.index(f"FUNCTION public.{funzione}(")
    return _MIGRAZIONE[inizio : _MIGRAZIONE.index("$function$;", inizio)]


def test_la_copertura_conta_le_colonne_della_copertura_per_comune() -> None:
    corpo = _corpo("data_coverage_at")
    elenco = corpo[corpo.index("num_nonnulls(") : corpo.index(") AS present")]
    colonne = re.findall(r"f\.(\w+)", elenco)
    attese = [v.misura.colonna for v in comune_layers(carica_catalogo())]
    assert colonne == attese
    assert f"q.present / {len(attese)}.0" in corpo


def test_la_quota_sul_fondo_senza_valore_e_non_misurata() -> None:
    corpo = _corpo("valley_height_at")
    assert "LEFT JOIN cell_static_factors f" in corpo
    assert "f.quota_sul_fondo_m IS NOT NULL AS measured" in corpo


def test_entrambe_con_i_diritti_delle_altre_tile() -> None:
    for funzione in ("valley_height_at", "data_coverage_at"):
        corpo = _corpo(funzione)
        assert "SECURITY DEFINER" in corpo
        assert "SET search_path = public, pg_temp" in corpo
        assert f"'public.{funzione}'" in corpo


def test_le_tile_non_portano_l_identificativo_della_cella() -> None:
    # ~metà del peso di una tile z8 (138): la SPA non lo legge.
    for funzione in ("valley_height_at", "data_coverage_at"):
        assert "AS cell_id" not in _corpo(funzione)
        assert "ORDER BY" not in _corpo(funzione)
