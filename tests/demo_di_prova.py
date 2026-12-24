"""Il pacchetto di prova della demo: lo usano i test e l'Action sulle PR.

Solo libreria standard: nell'Action gira con il ``python3`` di sistema.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import verifica_demo

#: Lo stretto perché il controllo riconosca un PMTiles v3: magia e intestazione.
TILE_FINTA = b"PMTiles\x03".ljust(127, b"\x00")


def _json(percorso: Path, contenuto: Any) -> None:
    percorso.parent.mkdir(parents=True, exist_ok=True)
    percorso.write_text(json.dumps(contenuto, sort_keys=True), encoding="utf-8")


def _impronta(percorso: Path) -> str:
    return hashlib.sha256(percorso.read_bytes()).hexdigest()


def indicizza(dati: Path, manifest: dict[str, Any]) -> None:
    """Riscrive ``file.json`` e ``manifest.json`` sui file presenti in ``dati``."""
    elenco = {
        p.relative_to(dati).as_posix(): {"byte": p.stat().st_size, "sha256": _impronta(p)}
        for p in sorted(dati.rglob("*"))
        if p.is_file() and p.relative_to(dati).as_posix() not in ("manifest.json", "file.json")
    }
    _json(dati / "file.json", elenco)
    manifest["byte_totali"] = sum(voce["byte"] for voce in elenco.values())
    manifest["sha256_file_json"] = _impronta(dati / "file.json")
    _json(dati / "manifest.json", manifest)


def scrivi_dati(dati: Path, istantanea: datetime) -> dict[str, Any]:
    """Scrive in ``dati`` un pacchetto valido e ne torna il manifest."""
    _json(dati / "api" / "aoi.json", {"aois": []})
    _json(dati / "comuni" / "indice.json", [])
    tiles = dati / "tiles"
    tiles.mkdir(parents=True, exist_ok=True)
    for nome in verifica_demo.VISTE:
        (tiles / f"{nome}.pmtiles").write_bytes(TILE_FINTA)
    quando = istantanea.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest: dict[str, Any] = {
        "formato": 1,
        "generato": quando,
        "istantanea": quando,
        "limen": "0.0.0",
        "commit": "prova",
        "aoi": ["it-puglia", "it-basilicata"],
        "celle": {"totale": 0, "complete": 0, "non_misurate": 0},
        "zoom_celle": [7, 10],
        "bollettino_dpc": True,
        "attribuzioni": ["Pacchetto di prova"],
    }
    indicizza(dati, manifest)
    return manifest


def main(argv: list[str]) -> int:
    archivio = Path(argv[0]).resolve()
    dati = archivio.parent / "demo-di-prova"
    scrivi_dati(dati, datetime.now(UTC) - timedelta(hours=1))
    verifica_demo.crea_archivio(dati, archivio)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
