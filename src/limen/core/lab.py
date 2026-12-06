"""Le regole del laboratorio (#834): quali misure corre e quale programma segue.

Il laboratorio esegue solo **comandi di misura** di ``limen``, ognuno con le
sue variabili ``LIMEN_*`` e, per chi le accetta, le sue opzioni. Nessuno di
questi comandi tocca il motore o le allerte: leggono, rigiocano, scrivono un
report. Un comando che non è qui non parte, e una variabile fuori dai prefissi
del suo comando nemmeno.

Il **programma** (``config/lab_programma.yaml``) è l'elenco delle issue che
misurano quanto Limen prevede, ciascuna con le sue corse o con il motivo per
cui oggi non ne ha. Il container lo mette in coda a ogni avvio; la pagina
``#/laboratorio`` lo mostra per issue.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.models.hazard import HazardType


@dataclass(frozen=True, slots=True)
class Comando:
    """Un comando di misura: le variabili che accetta, e se vuole una regione."""

    prefissi: tuple[str, ...]
    aoi: str | None = None
    vietate: frozenset[str] = field(default_factory=frozenset)
    #: Variabili con un valore imposto: senza, il comando non parte.
    obbligatorie: Mapping[str, str] = field(default_factory=dict)
    argomenti: bool = False


COMANDI: dict[str, Comando] = {
    # LIMEN_BACKTEST_SFIDANTE scrive il tag `promoted` di MLflow: la promozione
    # è una decisione umana, mai una corsa del laboratorio.
    "backtest": Comando(
        ("LIMEN_BACKTEST_",),
        aoi="LIMEN_BACKTEST_AOI",
        vietate=frozenset({"LIMEN_BACKTEST_SFIDANTE"}),
    ),
    # Le portate dall'EWDS, mai dall'API pubblica di GloFAS: un backtest di
    # due anni su una regione sono decine di migliaia di chiamate, e un 429 su
    # quell'API spegne il ramo fluviale della produzione fino a mezzanotte.
    # E la pioggia osservata (dall'istanza Open-Meteo propria), mai la
    # modalità `issued`/`both`: l'archivio delle previsioni emesse è
    # sull'API pubblica, e il 5/12/2026 la prima corsa del laboratorio
    # (Emilia-Romagna, 18 mesi) ha preso un 429 dopo un minuto.
    "backtest-flood": Comando(
        ("LIMEN_BACKTEST_FLOOD_",),
        aoi="LIMEN_BACKTEST_FLOOD_AOI",
        obbligatorie={
            "LIMEN_BACKTEST_FLOOD_PORTATE": "ewds",
            "LIMEN_BACKTEST_FLOOD_MODE": "observed",
        },
    ),
    "backtest-wildfire": Comando(("LIMEN_BACKTEST_WILDFIRE_",), aoi="LIMEN_BACKTEST_WILDFIRE_AOI"),
    "verifiche-report": Comando(("LIMEN_VERIFICHE_",)),
    "shadow-report": Comando(("LIMEN_SHADOW_",)),
    "misura": Comando((), argomenti=True),
    "misura-coltivi": Comando((), argomenti=True),
    "catalogo-verita": Comando(()),
    "benchmark": Comando(("LIMEN_BENCHMARK_",)),
}

#: Le variabili che nessun figlio eredita dalla shell del runner: le sole sono
#: quelle della riga, perché si vedono fra i parametri mostrati.
PREFISSI_DI_MISURA: tuple[str, ...] = tuple(
    sorted({p for c in COMANDI.values() for p in c.prefissi})
)


#: Un nome di variabile che porta una credenziale (#873).
_CREDENZIALE = ("KEY", "TOKEN", "PASSWORD", "SECRET", "DSN")

#: Le sole credenziali che una misura usa: il database delle misure e le fonti
#: dei dati (EWDS, EGMS, FIRMS, Open-Meteo, archivio oggetti, MLflow). Le altre
#: (chiavi dei modelli, token d'installazione e di MCP, posta, sensori dei
#: cittadini, tile, backup, KG) non entrano in una corsa: un planner o un
#: report non deve poterle leggere. Una credenziale nuova resta fuori finché
#: non si aggiunge qui.
CREDENZIALI_DI_MISURA: tuple[str, ...] = (
    "DB__CONNECTION_STRING",
    "COPERNICUS__",
    "EGMS",
    "FIRMS",
    "OBJECT_STORE__",
    "OPENMETEO__",
    "MLFLOW_",
)


def credenziale_esclusa(nome: str) -> bool:
    """Vero per una variabile con una credenziale che una corsa non usa."""
    maiuscolo = nome.upper()
    return any(c in maiuscolo for c in _CREDENZIALE) and not maiuscolo.startswith(
        CREDENZIALI_DI_MISURA
    )


class ParametriNonValidiError(ValueError):
    """Un comando, un parametro o un'opzione che il laboratorio non esegue."""


def valida(comando: str, parametri: Mapping[str, str], argomenti: list[str]) -> dict[str, str]:
    """Pure: il comando è di misura, le variabili sono sue, la regione è una sola.

    Una regione per esperimento: le metriche di una riga sono quelle di un
    report. Un confronto fra regioni sono più righe.
    """
    regola = COMANDI.get(comando)
    if regola is None:
        raise ParametriNonValidiError(
            f"comando non ammesso nel laboratorio: {comando} (ammessi: {', '.join(COMANDI)})"
        )
    fuori = sorted(k for k in parametri if not k.startswith(regola.prefissi) or k in regola.vietate)
    if fuori:
        raise ParametriNonValidiError(f"parametri non ammessi per {comando}: {', '.join(fuori)}")
    for chiave, valore in regola.obbligatorie.items():
        if parametri.get(chiave, "").strip() != valore:
            raise ParametriNonValidiError(f"{comando} vuole {chiave}={valore}")
    if argomenti and not regola.argomenti:
        raise ParametriNonValidiError(f"{comando} non prende opzioni: usa i parametri LIMEN_*")
    if regola.aoi is not None:
        aoi = parametri.get(regola.aoi, "").strip()
        if not aoi or "," in aoi:
            raise ParametriNonValidiError(f"serve {regola.aoi} con una sola regione")
    return dict(parametri)


def identita(
    comando: str,
    hazard: str | None,
    parametri: Mapping[str, str],
    argomenti: Sequence[str],
) -> str:
    """Pure: lo sha256 del JSON canonico di ciò che la misura esegue (#871).

    Il nome e la descrizione non contano: la stessa misura con un nome nuovo è
    la stessa misura. Il commit non conta neppure, perché lo dice il tentativo:
    rifare la stessa misura su un codice nuovo è un tentativo nuovo, non un
    esperimento nuovo.
    """
    canonico = json.dumps(
        {
            "argomenti": list(argomenti),
            "comando": comando,
            "hazard": hazard,
            "parametri": {k: parametri[k] for k in sorted(parametri)},
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonico.encode("utf-8")).hexdigest()


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Corsa(_Rigido):
    """Una misura del programma: diventa una riga di ``esperimenti``."""

    nome: str = Field(min_length=1)
    comando: str
    parametri: dict[str, str] = Field(default_factory=dict)
    argomenti: list[str] = Field(default_factory=list)
    pericolo: HazardType | None = None
    priorita: int = 0
    descrizione: str = ""

    @model_validator(mode="after")
    def _eseguibile(self) -> Self:
        valida(self.comando, self.parametri, self.argomenti)
        return self


class IssueLab(_Rigido):
    """Un'issue che misura quanto Limen prevede: le sue corse, o perché non ne ha."""

    numero: int = Field(gt=0)
    titolo: str
    pericolo: HazardType | None = None
    bloccata: str | None = None
    corse: list[Corsa] = Field(default_factory=list)

    @model_validator(mode="after")
    def _corse_o_motivo(self) -> Self:
        if bool(self.corse) == bool(self.bloccata):
            raise ValueError(f"#{self.numero}: o le corse o il motivo del blocco, uno dei due")
        return self


class Programma(_Rigido):
    issue: list[IssueLab]

    @model_validator(mode="after")
    def _nomi_unici(self) -> Self:
        nomi = [c.nome for i in self.issue for c in i.corse]
        doppi = sorted({n for n in nomi if nomi.count(n) > 1})
        if doppi:
            raise ValueError(f"nomi ripetuti nel programma: {', '.join(doppi)}")
        return self


def leggi_programma(testo: str) -> Programma:
    return Programma.model_validate(yaml.safe_load(testo))


@cache
def programma() -> Programma:
    """Il programma versionato nel pacchetto."""
    testo = resources.files("limen.config").joinpath("lab_programma.yaml").read_text("utf-8")
    return leggi_programma(testo)


__all__ = [
    "COMANDI",
    "CREDENZIALI_DI_MISURA",
    "PREFISSI_DI_MISURA",
    "Comando",
    "Corsa",
    "IssueLab",
    "ParametriNonValidiError",
    "Programma",
    "credenziale_esclusa",
    "identita",
    "leggi_programma",
    "programma",
    "valida",
]
