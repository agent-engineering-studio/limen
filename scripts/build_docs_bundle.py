#!/usr/bin/env python3
"""Porta le pagine di `docs/guida/` dentro il bundle del frontend.

Perché un file generato invece di importare il Markdown direttamente. La SPA
si costruisce con il contesto Docker limitato a `frontend/`: `docs/` non
esiste dentro l'immagine, quindi un `import "../../docs/..."` funzionerebbe
in sviluppo e fallirebbe nella build di produzione — il caso peggiore, un
guasto che si vede solo in fondo. Il generato vive dentro `frontend/src`,
quindi la build funziona ovunque, e un test verifica che sia allineato al
Markdown: la fonte di verità resta `docs/guida/`.

Un valore degli YAML si scrive `{{param:landslide.weights.static}}`: il primo
segmento è il file in `config/hazards/` (o `alert_rule`), gli altri la chiave;
un segmento numerico è il posto in una lista. `{{param%:…}}` scrive il valore
in centesimi (0,35 diventa 35). Una chiave che non esiste, o che
non è un valore singolo, ferma la generazione.

Uso: `uv run python scripts/build_docs_bundle.py`.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
GUIDA = ROOT / "docs" / "guida"
CONTENT = ROOT / "frontend" / "src" / "content"
CONFIG = ROOT / "src" / "limen" / "config"
PARAM = re.compile(r"\{\{param(%?):([^{}\n]+)\}\}")

# (sorgente italiana in docs/guida, generato in frontend/src/content, prefisso
# delle costanti). La traduzione inglese è la stessa sorgente con `.en.md`.
PAGES: tuple[tuple[str, str, str], ...] = (
    ("limen.md", "guida.ts", "GUIDA"),
    ("integrazioni.md", "integrazioni.ts", "INTEGRAZIONI"),
    ("sensori.md", "sensori.ts", "SENSORI"),
    ("privacy.md", "privacy.ts", "PRIVACY"),
    ("partecipare.md", "partecipare.ts", "PARTECIPARE"),
    ("algoritmi.md", "algoritmi.ts", "ALGORITMI"),
    ("installare.md", "installare.ts", "INSTALLARE"),
)


def english(source: str) -> str:
    return source.removesuffix(".md") + ".en.md"


@cache
def _parameters(name: str) -> Any:
    if name == "alert_rule":
        path = CONFIG / "alert_rule.yaml"
    else:
        path = CONFIG / "hazards" / f"{name}.yaml"
    if not re.fullmatch(r"[a-z_]+", name) or not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _value(source: str, key: str, percent: bool = False) -> str:
    name, *path = key.split(".")
    node = _parameters(name)
    for segment in path:
        if isinstance(node, dict):
            node = node.get(segment)
        elif isinstance(node, list) and segment.isdigit() and int(segment) < len(node):
            node = node[int(segment)]
        else:
            node = None
    if node is None or isinstance(node, dict | list):
        raise SystemExit(f"{source}: {{{{param:{key}}}}} non è un valore degli YAML")
    if isinstance(node, bool):
        return str(node).lower()
    if not isinstance(node, int | float):
        return str(node)
    text = f"{node * 100 if percent else node:.10g}"
    return text if source.endswith(".en.md") else text.replace(".", ",")


def resolve_parameters(text: str, source: str) -> str:
    """I segnaposto `{{param:…}}` col valore degli YAML, scritto nella lingua di ``source``."""
    resolved = PARAM.sub(lambda m: _value(source, m.group(2), percent=bool(m.group(1))), text)
    if "{{param" in resolved:
        raise SystemExit(f"{source}: segnaposto {{{{param:…}}}} scritto male")
    return resolved


def _read(source: str) -> str:
    text = (GUIDA / source).read_text(encoding="utf-8")
    if not text.startswith("# "):
        raise SystemExit(f"{source}: manca il titolo di primo livello")
    return resolve_parameters(text, source)


def build(source: str = "limen.md", prefix: str = "GUIDA") -> str:
    en = english(source)
    return (
        "// GENERATO DA scripts/build_docs_bundle.py — non modificare a mano.\n"
        f"// Le fonti sono docs/guida/{source} e {en}; "
        "rigenera con `uv run python scripts/build_docs_bundle.py`.\n"
        "\n"
        f"export const {prefix}_FILE = {json.dumps('docs/guida/' + source)};\n"
        f"export const {prefix}_FILE_EN = {json.dumps('docs/guida/' + en)};\n"
        "\n"
        f"export const {prefix}_MARKDOWN = {json.dumps(_read(source), ensure_ascii=False)};\n"
        "\n"
        f"export const {prefix}_MARKDOWN_EN = {json.dumps(_read(en), ensure_ascii=False)};\n"
    )


if __name__ == "__main__":
    CONTENT.mkdir(parents=True, exist_ok=True)
    for source, target, prefix in PAGES:
        out = CONTENT / target
        out.write_text(build(source, prefix), encoding="utf-8")
        print(f"scritto {out.relative_to(ROOT)}")
