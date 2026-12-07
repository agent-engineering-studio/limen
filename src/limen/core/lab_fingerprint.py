"""L'impronta di un esperimento del laboratorio: misura, codice e dati (#871).

:func:`limen.core.lab.identita` dice *che cosa* misura una corsa (comando,
pericolo, parametri, argomenti) e non cambia col codice: è la stessa misura
rifatta. L'impronta qui è più stretta: la stessa misura **sullo stesso codice,
con lo stesso motore e sugli stessi dati**. Due corse con la stessa impronta
devono dare gli stessi numeri; rifarla è spendere ore per rileggere un
risultato che il registro ha già.

Entrano nell'impronta:

* il comando, il pericolo e i parametri normalizzati (regione, periodo,
  fonti, numeri, percorsi), gli argomenti;
* il commit del codice;
* per il pericolo (o per tutti, se il comando non ne ha uno) la
  ``model_version`` dello YAML e lo sha256 del file;
* l'istantanea dei dati: l'impronta del catalogo della verità, l'ultima
  versione di ogni ``(source, dataset)`` di ``dataset_versions`` e lo sha256
  degli ingressi letti dai prerequisiti.

Un pezzo che non si legge (database giù, niente git) entra come ``None``:
l'impronta allora dice «non so», e due corse che non sanno non sono uguali
per caso, perché il resto deve coincidere lo stesso.

Tutto qui è puro: raccogliere i pezzi è di :mod:`limen.cli.lab_fingerprint`.
"""

from __future__ import annotations

import hashlib
import json
import math
import posixpath
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from limen.core.lab import COMANDI, command_hazard

#: Cambia se cambia il modo di calcolare l'impronta: impronte di versioni
#: diverse non si confrontano.
SCHEMA = 1

#: Le variabili che portano un elenco di fonti: l'ordine non conta.
_FONTI = ("SORGENTI", "SOURCES", "FONTI")
_VERI = {
    "true": "true",
    "yes": "true",
    "on": "true",
    "false": "false",
    "no": "false",
    "off": "false",
}


@dataclass(frozen=True, slots=True)
class EngineVersion:
    """Il motore di un pericolo: la versione dichiarata e il file da cui viene."""

    model_version: str | None
    yaml_sha256: str | None


@dataclass(frozen=True, slots=True)
class DataSnapshot:
    """I dati che una corsa legge, per identificativo e non per contenuto."""

    catalogue: str | None = None
    #: ``"source/dataset" -> version`` dell'ultima riga di ogni coppia;
    #: ``None`` se il registro non si è letto.
    dataset_versions: Mapping[str, str] | None = None
    #: Lo sha256 di ogni file letto dai prerequisiti (``dopo:``).
    inputs: Sequence[str] = ()


@dataclass(frozen=True, slots=True)
class FingerprintInputs:
    comando: str
    hazard: str | None
    parametri: Mapping[str, str]
    argomenti: Sequence[str]
    commit: str | None
    engines: Mapping[str, EngineVersion]
    data: DataSnapshot = field(default_factory=DataSnapshot)


def _numero(valore: str) -> str | None:
    """Un numero nella sua forma più corta: ``0.50``, ``.5`` e ``5e-1`` sono ``0.5``."""
    try:
        x = float(valore)
    except ValueError:
        return None
    if not math.isfinite(x):
        return None
    if x.is_integer() and abs(x) < 1e15:
        return str(int(x))
    return repr(x)


def _percorso(valore: str) -> str:
    prefisso = ""
    if valore.startswith("dopo:"):
        prefisso, valore = "dopo:", valore.removeprefix("dopo:")
    if "://" in valore or "/" not in valore:
        return prefisso + valore
    return prefisso + posixpath.normpath(valore.replace("\\", "/"))


def _istante(valore: str) -> str:
    """Un istante in UTC ISO; una data sola resta una data. Altrimenti com'è."""
    testo = valore.strip()
    if len(testo) == 10:
        return testo
    try:
        dt = datetime.fromisoformat(testo.replace("Z", "+00:00"))
    except ValueError:
        return testo
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).isoformat()


def normalise_value(chiave: str, valore: str, comando: str) -> str:
    """Pure: un parametro nella forma che non dipende da come è stato scritto."""
    regola = COMANDI.get(comando)
    v = valore.strip()
    if regola is not None and regola.aoi == chiave:
        return v.lower()
    if regola is not None and regola.window is not None and chiave in regola.window:
        return _istante(v)
    if any(f in chiave.upper() for f in _FONTI):
        return ",".join(sorted({p.strip() for p in v.split(",") if p.strip()}))
    if v.lower() in _VERI:
        return _VERI[v.lower()]
    if (n := _numero(v)) is not None:
        return n
    if "," in v:
        return ",".join(_percorso(p.strip()) for p in v.split(","))
    return _percorso(v)


def normalise_parameters(comando: str, parametri: Mapping[str, str]) -> dict[str, str]:
    return {k.strip(): normalise_value(k.strip(), v, comando) for k, v in parametri.items()}


def _canonico(x: Any) -> Any:
    if isinstance(x, bool) or x is None or isinstance(x, (int, str)):
        return x
    if isinstance(x, float):
        if not math.isfinite(x):
            raise ValueError(f"numero non finito nell'impronta: {x}")
        return int(x) if x.is_integer() and abs(x) < 1e15 else repr(x)
    if isinstance(x, Mapping):
        return {str(k): _canonico(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_canonico(v) for v in x]
    raise TypeError(f"tipo non canonicalizzabile: {type(x).__name__}")


def canonical_json(obj: Any) -> str:
    """Pure: JSON con le chiavi in ordine, senza spazi, numeri in una forma sola."""
    return json.dumps(_canonico(obj), ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def fingerprint_document(inp: FingerprintInputs) -> dict[str, Any]:
    """Pure: ciò che si impronta, leggibile; si conserva accanto all'impronta."""
    hazard = command_hazard(inp.comando, inp.hazard, inp.argomenti)
    return {
        "schema": SCHEMA,
        "command": inp.comando,
        "hazard": hazard,
        "parameters": normalise_parameters(inp.comando, inp.parametri),
        "arguments": [a.strip() for a in inp.argomenti],
        "code": {"commit": inp.commit},
        "engine": {
            h: {"model_version": e.model_version, "yaml_sha256": e.yaml_sha256}
            for h, e in inp.engines.items()
            if hazard is None or h == hazard
        },
        "data": {
            "catalogue": inp.data.catalogue,
            "dataset_versions": (
                None if inp.data.dataset_versions is None else dict(inp.data.dataset_versions)
            ),
            "inputs": sorted(inp.data.inputs),
        },
    }


def fingerprint_of(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()


def experiment_fingerprint(inp: FingerprintInputs) -> str:
    """Pure: lo sha256 dell'esperimento. Stessi ingressi, stessa impronta."""
    return fingerprint_of(fingerprint_document(inp))


@dataclass(frozen=True, slots=True)
class PastRun:
    """Una corsa già fatta con la stessa impronta, per l'avviso di ``aggiungi``."""

    experiment_id: int
    name: str
    state: str
    attempt: int | None
    decision: str | None
    decision_note: str | None


def duplicate_warning(fingerprint: str, past: Sequence[PastRun]) -> str | None:
    """Pure: l'avviso per una misura già corsa (o in coda) con la stessa impronta.

    ``None`` se non ce n'è nessuna. Una corsa annullata non conta: non ha
    misurato niente."""
    viste = [p for p in past if p.state != "annullato"]
    if not viste:
        return None
    righe = [f"Stessa impronta {fingerprint[:12]} già nel registro:"]
    for p in viste:
        tentativo = f" tentativo {p.attempt}" if p.attempt is not None else ""
        decisione = f", decisione {p.decision}" if p.decision else ", nessuna decisione"
        nota = f" ({p.decision_note})" if p.decision_note else ""
        righe.append(f"  #{p.experiment_id} «{p.name}»{tentativo}: {p.state}{decisione}{nota}")
    righe.append("Usa --force per metterla in coda lo stesso.")
    return "\n".join(righe)


__all__ = [
    "SCHEMA",
    "DataSnapshot",
    "EngineVersion",
    "FingerprintInputs",
    "PastRun",
    "canonical_json",
    "duplicate_warning",
    "experiment_fingerprint",
    "fingerprint_document",
    "fingerprint_of",
    "normalise_parameters",
    "normalise_value",
]
