"""Il contratto di evidenza dei controlli in background del laboratorio (#978).

Ogni controllo (produzione per pericolo, canary GloFAS) scrive nelle sue
metriche, accanto ai campi di sempre, un blocco ``evidence`` con la stessa
forma: tipo di controllo, finestra in UTC e convenzione dei giorni civili,
versione della configurazione e del gate, release, provenienza e versione dei
dati, conteggi grezzi, copertura, esclusioni motivate, esito e motivi. I campi
vecchi restano dove sono: i report precedenti si leggono ancora.

Tre esiti, separati dalla revisione e dallo stato del job:

- ``GO``: il criterio è verificato e superato;
- ``NO-GO``: una violazione dimostrata. Un criterio indipendente che fallisce
  resta NO-GO anche se un altro non si può misurare;
- ``inconclusive``: l'evidenza necessaria non basta, l'esito non è risolto o la
  versione dei dati non è quella attesa. Non è un NO-GO e non autorizza niente.

Puro: niente database, rete o modello. Il blocco non porta segreti: chi lo
costruisce passa solo conteggi, date, versioni e motivi.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

SCHEMA = "limen.lab-evidence"
VERSION = 1

Outcome = Literal["GO", "NO-GO", "inconclusive"]


@dataclass(frozen=True, slots=True)
class Criterion:
    """Un criterio del gate con il suo esito e il motivo."""

    name: str
    outcome: Outcome
    reason: str = ""


def combine(criteria: Iterable[Criterion]) -> tuple[Outcome, list[str]]:
    """L'esito di più criteri indipendenti, con un motivo per ciascuno che non è GO.

    Un NO-GO vince su tutto, perché è una violazione dimostrata; poi un criterio
    non misurabile rende l'insieme ``inconclusive``; GO solo se tutti lo sono.
    Senza criteri non si sa niente: ``inconclusive``."""
    items = list(criteria)
    reasons = [f"{c.name}: {c.reason}" for c in items if c.outcome != "GO" and c.reason]
    if any(c.outcome == "NO-GO" for c in items):
        return "NO-GO", reasons
    if not items or any(c.outcome == "inconclusive" for c in items):
        return "inconclusive", reasons or ["nessun criterio misurato"]
    return "GO", reasons


def config_version(paths: Sequence[Path]) -> list[dict[str, str]]:
    """Il nome e lo sha256 di ogni file di configurazione che il gate legge."""
    return [{"file": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]


def evidence(
    *,
    check: str,
    window_from: datetime | None,
    window_to: datetime | None,
    civil_days: str | None,
    config: Sequence[Mapping[str, str]],
    release: Mapping[str, Any],
    data: Mapping[str, Any],
    counts: Mapping[str, Any],
    coverage: Mapping[str, Any],
    exclusions: Sequence[Mapping[str, Any]],
    criteria: Sequence[Criterion],
    artifacts: Sequence[str] = (),
) -> dict[str, Any]:
    """Il blocco ``evidence`` di un controllo. L'esito è :func:`combine` dei criteri."""
    outcome, reasons = combine(criteria)
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "check": check,
        "window": {
            "from": None if window_from is None else window_from.isoformat(),
            "to": None if window_to is None else window_to.isoformat(),
            "timezone": "UTC",
            "civil_days": civil_days,
        },
        "config": [dict(c) for c in config],
        "release": dict(release),
        "data": dict(data),
        "counts": dict(counts),
        "coverage": dict(coverage),
        "exclusions": [dict(e) for e in exclusions],
        "criteria": [{"name": c.name, "outcome": c.outcome, "reason": c.reason} for c in criteria],
        "outcome": outcome,
        "reasons": reasons,
        "artifacts": list(artifacts),
    }


__all__ = [
    "SCHEMA",
    "VERSION",
    "Criterion",
    "Outcome",
    "combine",
    "config_version",
    "evidence",
]
