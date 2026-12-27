"""Gli edifici sensibili (#1127) stanno accanto al punteggio, mai dentro."""

from __future__ import annotations

from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src" / "limen"

#: Chi può nominare la tabella: carica, legge per l'API, conta, esclude dal backup.
_AMMESSI = {
    "config/dati.yaml",
    "config/settings.py",
    "data/migrations/141_osm_edifici.sql",
    "data/repos/edifici_repo.py",
    "integrations/osm/edifici.py",
}


def test_nessun_motore_o_allerta_legge_gli_edifici() -> None:
    trovati = {
        str(f.relative_to(_SRC))
        for f in _SRC.rglob("*")
        if f.suffix in {".py", ".sql", ".yaml"} and "osm_edifici" in f.read_text(encoding="utf-8")
    }
    # `osm_edifici.gpkg` e `sync_osm_edifici` sono il file e il suo caricamento.
    assert (
        trovati
        - {
            "cli/fetch_static.py",
            "cli/bootstrap_static.py",
            "integrations/osm/__init__.py",
        }
        == _AMMESSI
    )


def test_solo_l_endpoint_usa_il_repo() -> None:
    usano = {
        str(f.relative_to(_SRC))
        for f in _SRC.rglob("*.py")
        if "edifici_repo" in f.read_text(encoding="utf-8")
    }
    assert usano == {"api/endpoints/comuni.py"}
