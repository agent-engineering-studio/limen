"""Adatta ``ruoli.sql`` di un backup di Limen a PostgreSQL Flexible Server.

    python3 -I ruoli_azure.py <cartella del backup> [--admin limen]

Su Azure l'amministratore non è superuser: ``limen restore`` esegue
``ruoli.sql`` prima del dump e si ferma su ogni errore che non sia fra quelli
ammessi (``_ERRORI_AMMESSI`` in ``limen.data.backup``). Qui si tolgono le
righe che Azure rifiuta di sicuro:

* i ruoli che sul server esistono già o sono suoi (l'amministratore,
  ``postgres``, ``azure*``, ``pg_*``): né CREATE né ALTER;
* gli attributi che solo un superuser può toccare (SUPERUSER, REPLICATION,
  BYPASSRLS e i loro NO…);
* ``GRANTED BY …`` (il concedente di origine qui non esiste) e le membership
  nei ruoli predefiniti ``pg_*``.

Poi riscrive byte e sha256 di ``ruoli.sql`` nel manifest, che il ripristino
verifica. L'originale resta accanto come ``ruoli.sql.origine`` (fuori dal
manifest, quindi ignorato). Rieseguibile: lavora sempre dall'originale.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ATTRIBUTI_SUPERUSER = re.compile(r"\s+(NO)?(SUPERUSER|REPLICATION|BYPASSRLS)\b", re.IGNORECASE)
GRANTED_BY = re.compile(r"\s+GRANTED BY\s+(\"[^\"]+\"|\S+?)(?=\s*;|\s*$)", re.IGNORECASE)
CREATE = re.compile(r'^CREATE ROLE ("[^"]+"|\S+?);', re.IGNORECASE)
ALTER = re.compile(r'^ALTER ROLE ("[^"]+"|\S+?)\s', re.IGNORECASE)
GRANT = re.compile(r'^GRANT ("[^"]+"|\S+?) TO ("[^"]+"|\S+?)[\s;]', re.IGNORECASE)


def _nome(token: str) -> str:
    return token[1:-1] if token.startswith('"') else token


def _di_sistema(nome: str, admin: str) -> bool:
    return nome in {admin, "postgres", "azuresu"} or nome.startswith(("azure", "pg_"))


def adatta(testo: str, admin: str) -> tuple[str, list[str]]:
    righe, note = [], []
    for riga in testo.splitlines():
        if m := CREATE.match(riga):
            if _di_sistema(_nome(m.group(1)), admin):
                note.append(f"tolta: {riga}")
                continue
        elif m := ALTER.match(riga):
            nome = _nome(m.group(1))
            if _di_sistema(nome, admin):
                note.append(f"tolta: {riga}")
                continue
            if re.search(r"\bSUPERUSER\b", riga, re.IGNORECASE) and not re.search(
                r"\bNOSUPERUSER\b", riga, re.IGNORECASE
            ):
                note.append(f"{nome} era SUPERUSER all'origine: su Azure non lo è")
            nuova = ATTRIBUTI_SUPERUSER.sub("", riga)
            if re.fullmatch(r'ALTER ROLE ("[^"]+"|\S+) WITH;', nuova):
                continue
            riga = nuova
        elif m := GRANT.match(riga):
            concesso, a_chi = _nome(m.group(1)), _nome(m.group(2))
            if concesso.startswith("pg_") or (a_chi != admin and _di_sistema(a_chi, admin)):
                note.append(f"tolta: {riga}")
                continue
            riga = GRANTED_BY.sub("", riga)
        righe.append(riga)
    return "\n".join(righe) + "\n", note


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("cartella", type=Path, help="backup/<istante>/ con manifest.json")
    p.add_argument("--admin", default="limen", help="login amministratore su Azure")
    a = p.parse_args()

    manifest_path = a.cartella / "manifest.json"
    ruoli = a.cartella / "ruoli.sql"
    origine = a.cartella / "ruoli.sql.origine"
    if not manifest_path.is_file() or not ruoli.is_file():
        sys.exit(f"{a.cartella}: mancano manifest.json o ruoli.sql")
    if not origine.exists():
        origine.write_bytes(ruoli.read_bytes())

    testo, note = adatta(origine.read_text(encoding="utf-8"), a.admin)
    ruoli.write_text(testo, encoding="utf-8")
    dati = ruoli.read_bytes()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["file"]["ruoli.sql"] = {
        "byte": len(dati),
        "sha256": hashlib.sha256(dati).hexdigest(),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    for n in note:
        print(f"[ruoli] {n}", file=sys.stderr)
    print(f"[ruoli] {ruoli}: {len(note)} righe adattate, manifest aggiornato", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
