"""I componenti di ``#/collegamenti`` sono quelli dei breakdown dei motori.

``frontend/src/lib/collegamenti.ts`` li nomina come
``componente:<pericolo>.<chiave>``: una chiave che il motore non ha, o un
componente del motore che la pagina non mostra, rende falso il grafo.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import pytest
import yaml

from limen.core.models.risk import (
    ComponentBreakdown,
    FloodBreakdown,
    HazardBreakdown,
    WildfireBreakdown,
)

_RADICE = Path(__file__).resolve().parents[2]
_TS = _RADICE / "frontend" / "src" / "lib" / "collegamenti.ts"


@pytest.mark.parametrize(
    ("pericolo", "modello"),
    [
        ("landslide", ComponentBreakdown),
        ("flood", FloodBreakdown),
        ("wildfire", WildfireBreakdown),
    ],
)
def test_componenti_del_grafo(pericolo: str, modello: type[HazardBreakdown]) -> None:
    testo = _TS.read_text(encoding="utf-8")
    chiavi = sorted(set(re.findall(rf"componente:{pericolo}\.([a-z_]+)", testo)))
    assert chiavi
    assert not set(chiavi) - set(modello.model_fields), "chiavi che il breakdown non ha"

    # Ogni campo riceve un valore diverso: `components()` deve restituire
    # proprio quelli, né uno di più né uno di meno.
    valori = {chiave: (i + 1) / 10 for i, chiave in enumerate(chiavi)}
    componenti = modello.model_construct(**valori).components()
    assert sorted(componenti.values()) == sorted(valori.values())


def _yaml(pericolo: str) -> dict[str, Any]:
    percorso = _RADICE / "src/limen/config/hazards" / f"{pericolo}.yaml"
    dati: dict[str, Any] = yaml.safe_load(percorso.read_text(encoding="utf-8"))
    return dati


def test_pesi_scritti_nel_grafo() -> None:
    testo = _TS.read_text(encoding="utf-8")
    frana = _yaml("landslide")
    pesi = frana["weights"]
    attesi = {
        "landslide.s": f"Peso {pesi['static']:.2f}",
        "landslide.m": f"Peso {pesi['meteo']:.2f}",
        "landslide.e": f"Peso {pesi['seismic']:.2f}",
        "landslide.f": f"Peso {pesi['fire']:.2f}",
        "landslide.h": f"Peso {pesi['hydrology']:.2f}",
        "landslide.k": f"vale il {frana['kinematic']['weights']['k'] * 100:.0f} %",
    }
    incendio = _yaml("wildfire")["weights"]
    attesi["wildfire.fuel"] = f"peso {incendio['fuel']:.2f}"
    attesi["wildfire.slope"] = f"Peso {incendio['slope']:.2f}"
    for chiave, frase in attesi.items():
        blocco = testo.split(f'"componente:{chiave}",', 1)[1].split("componente(", 1)[0]
        assert frase.replace(".", ",") in blocco, chiave
        numero = frase.split()[-1] if "%" not in frase else frase.split()[-2]
        assert len(re.findall(re.escape(numero), blocco)) >= 1, f"{chiave}: inglese"
    formula = "({base:.2f} + {fuel:.2f} fuel + {slope:.2f} slope)".format(**incendio)
    assert formula in testo


def test_ancore_degli_algoritmi() -> None:
    def ancora(titolo: str) -> str:
        semplice = unicodedata.normalize("NFD", titolo)
        semplice = re.sub(r"[\u0300-\u036f]", "", semplice).lower()
        return re.sub(r"[^a-z0-9]+", "-", semplice).strip("-")

    guida = (_RADICE / "docs/guida/algoritmi.md").read_text(encoding="utf-8")
    esistenti = {ancora(x) for x in re.findall(r"^#{2,3} (.+)$", guida, re.M)}
    sezioni = _TS.with_name("sezioni-algoritmi.ts")
    testo = _TS.read_text(encoding="utf-8") + sezioni.read_text(encoding="utf-8")
    mappe = re.findall(r"const SEZIONE\w*: Record<\w+, string> = \{(.*?)\};", testo, re.S)
    assert len(mappe) == 2
    usate = {x for m in mappe for x in re.findall(r': "([^"]+)"', m)}
    assert usate <= esistenti, usate - esistenti
