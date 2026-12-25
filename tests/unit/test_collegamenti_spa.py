"""I componenti di ``#/collegamenti`` sono quelli dei breakdown dei motori.

``frontend/src/lib/collegamenti.ts`` li nomina come
``componente:<pericolo>.<chiave>``: una chiave che il motore non ha, o un
componente del motore che la pagina non mostra, rende falso il grafo.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from limen.core.models.risk import (
    ComponentBreakdown,
    FloodBreakdown,
    HazardBreakdown,
    WildfireBreakdown,
)

_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "collegamenti.ts"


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
