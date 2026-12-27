"""`docs/README.md` è l'indice della wiki: una pagina nuova deve comparirci."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"


def test_ogni_pagina_e_nell_indice() -> None:
    indice = (DOCS / "README.md").read_text(encoding="utf-8")
    pagine = [p for cartella in (".", "guida", "adr") for p in (DOCS / cartella).glob("*.md")]
    mancanti = [
        nome
        for p in pagine
        if (nome := p.relative_to(DOCS).as_posix()) != "README.md" and f"(./{nome})" not in indice
    ]
    assert mancanti == []
