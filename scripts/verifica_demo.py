"""Controlla il pacchetto ``demo-data.tar.gz`` e lo estrae, o non lascia nulla.

Gira nell'Action prima di installare qualunque dipendenza: solo libreria
standard. Con ``--crea-da`` l'archivio si crea prima (scripts/pubblica_demo.sh).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

#: ``tetto_mb`` di src/limen/config/demo_export.yaml, che qui non si può leggere.
TETTO_MB = 200
_MB = 1_000_000

#: I nomi di ``limen.demo.tile.VISTE``: un test li confronta.
VISTE: tuple[str, ...] = (
    *(
        f"celle_{pericolo}_{ore}"
        for pericolo in ("landslide", "flood", "wildfire", "multi")
        for ore in (0, 24, 48, 72)
    ),
    "regioni",
    "comuni",
    "dpc",
    "bruciate",
    "divergenza",
)

_PMTILES_V3 = b"PMTiles\x03"
_INTESTAZIONE_PMTILES = 127
_CHIAVI_MANIFEST = frozenset(
    {
        "formato",
        "generato",
        "istantanea",
        "limen",
        "commit",
        "aoi",
        "celle",
        "byte_totali",
        "sha256_file_json",
        "zoom_celle",
        "bollettino_dpc",
        "attribuzioni",
    }
)
_FUORI_DALL_ELENCO = frozenset({"manifest.json", "file.json"})
_ANTICIPO = timedelta(minutes=10)
_VECCHIA = timedelta(hours=24)


class PacchettoNonValidoError(Exception):
    """Il pacchetto non si pubblica."""


def crea_archivio(dati: Path, archivio: Path) -> None:
    """Archivia il contenuto di ``dati``: stessi file, stessi byte."""
    file = sorted(
        (p.relative_to(dati).as_posix(), p)
        for p in dati.rglob("*")
        # exFAT e il Finder seminano `._*` e `.DS_Store`: non sono dati.
        if (p.is_symlink() or not p.is_dir())
        and p.name != ".DS_Store"
        and not p.name.startswith("._")
    )
    with (
        archivio.open("wb") as f,
        gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar,
    ):
        for nome, percorso in file:
            membro = tar.gettarinfo(percorso, arcname=nome)
            membro.uid = membro.gid = 0
            membro.uname = membro.gname = ""
            membro.mtime = 0
            membro.mode = 0o644
            # Un nome di file in più sullo stesso inode diventerebbe un link.
            if membro.islnk():
                membro.type, membro.linkname = tarfile.REGTYPE, ""
                membro.size = percorso.stat().st_size
            if membro.isreg():
                with percorso.open("rb") as contenuto:
                    tar.addfile(membro, contenuto)
            else:
                tar.addfile(membro)


def _membri(tar: tarfile.TarFile, tetto: int) -> list[tarfile.TarInfo]:
    """I membri da estrarre, controllati tutti prima di scrivere il primo."""
    visti: set[PurePosixPath] = set()
    membri: list[tarfile.TarInfo] = []
    totale = 0
    for membro in tar:
        percorso = PurePosixPath(membro.name)
        if percorso.is_absolute() or ".." in percorso.parts:
            raise PacchettoNonValidoError(f"percorso non ammesso: {membro.name!r}")
        if not (membro.isreg() or membro.isdir()) or membro.issparse():
            raise PacchettoNonValidoError(f"né file né cartella: {membro.name!r}")
        if percorso in visti:
            raise PacchettoNonValidoError(f"nome doppio: {membro.name!r}")
        visti.add(percorso)
        totale += membro.size
        if totale > tetto:
            raise PacchettoNonValidoError(f"il contenuto supera il tetto di {tetto // _MB} MB")
        membri.append(membro)
    return membri


def _sha256(percorso: Path) -> str:
    with percorso.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _json(percorso: Path) -> dict[str, Any]:
    if not percorso.is_file():
        raise PacchettoNonValidoError(f"manca {percorso.name}")
    contenuto = json.loads(percorso.read_text(encoding="utf-8"))
    if not isinstance(contenuto, dict):
        raise PacchettoNonValidoError(f"{percorso.name} non è un oggetto")
    return contenuto


def _controlla_file(dati: Path, manifest: dict[str, Any]) -> None:
    elenco = _json(dati / "file.json")
    if _sha256(dati / "file.json") != manifest["sha256_file_json"]:
        raise PacchettoNonValidoError("file.json non ha l'impronta scritta nel manifest")
    presenti = {p.relative_to(dati).as_posix(): p for p in dati.rglob("*") if p.is_file()}
    in_piu = presenti.keys() - elenco.keys() - _FUORI_DALL_ELENCO
    mancanti = elenco.keys() - presenti.keys()
    if in_piu or mancanti:
        raise PacchettoNonValidoError(
            f"file in più: {sorted(in_piu)[:5]!r}; mancanti: {sorted(mancanti)[:5]!r}"
        )
    for nome, voce in elenco.items():
        percorso = presenti[nome]
        if (
            not isinstance(voce, dict)
            or percorso.stat().st_size != voce.get("byte")
            or _sha256(percorso) != voce.get("sha256")
        ):
            raise PacchettoNonValidoError(f"impronta o byte diversi: {nome!r}")


def _controlla_tile(dati: Path) -> None:
    for vista in VISTE:
        percorso = dati / "tiles" / f"{vista}.pmtiles"
        if not percorso.is_file():
            raise PacchettoNonValidoError(f"manca l'archivio di tile {vista}")
        with percorso.open("rb") as f:
            testa = f.read(_INTESTAZIONE_PMTILES)
        if len(testa) < _INTESTAZIONE_PMTILES or not testa.startswith(_PMTILES_V3):
            raise PacchettoNonValidoError(f"{vista}.pmtiles non è un PMTiles v3")


def _controlla_data(manifest: dict[str, Any], adesso: datetime) -> list[str]:
    istantanea = datetime.fromisoformat(str(manifest["istantanea"]))
    if istantanea.tzinfo is None:
        raise PacchettoNonValidoError("l'istantanea non dice il fuso")
    if istantanea - adesso > _ANTICIPO:
        raise PacchettoNonValidoError(f"l'istantanea è nel futuro: {istantanea.isoformat()}")
    if adesso - istantanea > _VECCHIA:
        return [f"la fotografia ha più di 24 ore: è del {istantanea.isoformat()}"]
    return []


def verifica(archivio: Path, destinazione: Path, *, tetto_mb: int, adesso: datetime) -> list[str]:
    """Estrae ``archivio`` in ``destinazione`` se è integro; torna gli avvisi.

    Raises:
        PacchettoNonValidoError: e allora ``destinazione`` non è stata creata.
    """
    tetto = tetto_mb * _MB
    if destinazione.exists():
        raise PacchettoNonValidoError(f"la destinazione esiste già: {destinazione}")
    if not archivio.is_file():
        raise PacchettoNonValidoError(f"archivio assente: {archivio}")
    if archivio.stat().st_size > tetto:
        raise PacchettoNonValidoError(f"l'archivio supera il tetto di {tetto_mb} MB")

    creata = next((p for p in reversed(destinazione.parents) if not p.exists()), None)
    provvisoria: Path | None = None
    riuscita = False
    try:
        with tarfile.open(archivio, "r:gz") as tar:
            membri = _membri(tar, tetto)
            destinazione.parent.mkdir(parents=True, exist_ok=True)
            provvisoria = Path(tempfile.mkdtemp(prefix=".demo-", dir=destinazione.parent))
            tar.extractall(provvisoria, members=membri, filter="data")
        manifest = _json(provvisoria / "manifest.json")
        if assenti := _CHIAVI_MANIFEST - manifest.keys():
            raise PacchettoNonValidoError(f"nel manifest mancano: {sorted(assenti)}")
        if manifest["formato"] != 1:
            raise PacchettoNonValidoError(f"formato non riconosciuto: {manifest['formato']!r}")
        avvisi = _controlla_data(manifest, adesso)
        _controlla_file(provvisoria, manifest)
        _controlla_tile(provvisoria)
        provvisoria.chmod(0o755)
        provvisoria.rename(destinazione)
        riuscita = True
    except (tarfile.TarError, OSError, EOFError, ValueError, zlib.error) as errore:
        raise PacchettoNonValidoError(f"pacchetto illeggibile: {errore!r}") from errore
    finally:
        if not riuscita:
            if provvisoria is not None:
                shutil.rmtree(provvisoria, ignore_errors=True)
            if creata is not None and creata.exists():
                shutil.rmtree(creata, ignore_errors=True)
    return avvisi


def _riepilogo(archivio: Path, dati: Path) -> str:
    manifest = _json(dati / "manifest.json")
    contenuto = sum(p.stat().st_size for p in dati.rglob("*") if p.is_file())
    return (
        f"istantanea: {manifest['istantanea']}\n"
        f"regioni: {', '.join(map(str, manifest['aoi']))}\n"
        f"peso: archivio {archivio.stat().st_size / _MB:.1f} MB, "
        f"contenuto {contenuto / _MB:.1f} MB\n"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Controlla ed estrae il pacchetto della demo.")
    parser.add_argument("archivio", type=Path)
    parser.add_argument("destinazione", type=Path, help="cartella che ancora non esiste")
    parser.add_argument("--tetto-mb", type=int, default=TETTO_MB)
    parser.add_argument("--crea-da", type=Path, help="crea prima l'archivio da questa cartella")
    args = parser.parse_args(argv)
    try:
        if args.crea_da is not None:
            crea_archivio(args.crea_da, args.archivio)
        avvisi = verifica(
            args.archivio, args.destinazione, tetto_mb=args.tetto_mb, adesso=datetime.now(UTC)
        )
    except PacchettoNonValidoError as errore:
        sys.stderr.write(f"pacchetto non valido: {errore}\n")
        return 1
    prefisso = "::warning::" if os.environ.get("GITHUB_ACTIONS") else "avviso: "
    for avviso in avvisi:
        sys.stdout.write(f"{prefisso}{avviso}\n")
    sys.stdout.write(_riepilogo(args.archivio, args.destinazione))
    return 0


if __name__ == "__main__":
    sys.exit(main())
