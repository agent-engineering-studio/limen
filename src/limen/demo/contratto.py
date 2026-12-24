"""Il contratto dell'esportazione: quali richieste, quali campi, quali file.

L'elenco dei campi è chiuso nei due sensi: un campo non dichiarato ferma
l'esportazione, così un dato nuovo dell'API non esce da solo e non sparisce in
silenzio. I nomi dei file li calcola anche la SPA (``lib/demo.ts``): i casi
condivisi stanno in ``tests/fixtures/demo_nomi.json``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any, Self
from urllib.parse import parse_qsl, unquote, urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Lo stesso lato della SPA: non è una scelta di chi esporta.
LATO_BLOCCO = 16
SENZA_QUERY = "fwi-normale"

_PERCORSO = re.compile(r"^[A-Za-z0-9_./-]+$")
_QUERY = re.compile(r"^[A-Za-z0-9_.-]*$")
_CELLA = re.compile(r"^([a-z0-9-]+)\|(\d+)\|(\d+)$")


class CampoNonDichiaratoError(ValueError):
    """Una risposta porta un campo che il contratto non nomina."""

    def __init__(self, dove: str, percorso: str) -> None:
        super().__init__(f"{dove}: campo non dichiarato {percorso!r} in demo_export.yaml")
        self.dove = dove
        self.percorso = percorso


def nome_file(richiesta: str) -> str:
    """Il file, sotto ``data/api/``, della risposta a ``richiesta``."""
    pezzi = urlsplit(richiesta)
    if (
        not pezzi.path.startswith("/api/")
        or not _PERCORSO.match(pezzi.path)
        or ".." in richiesta
        or pezzi.netloc
    ):
        raise ValueError(f"richiesta non esportabile: {richiesta!r}")
    base = pezzi.path.removeprefix("/api/").strip("/").replace("/", "_")
    query = sorted(parse_qsl(pezzi.query, keep_blank_values=True))
    if any(not _QUERY.match(x) for coppia in query for x in coppia):
        raise ValueError(f"query non esportabile: {richiesta!r}")
    coda = "-".join(f"{k}-{v}" for k, v in query)
    return f"{base}__{coda}.json" if coda else f"{base}.json"


def chiave(richiesta: str) -> str:
    """La chiave di una risposta nei file raggruppati (comuni e celle).

    Query in ordine alfabetico; per una cella solo ciò che segue il suo id, che
    sta già nella chiave esterna. ``fwi-normale`` ha una risposta sola per
    cella: la query ripete numeri della scheda, arrotondati dalla SPA.
    """
    pezzi = urlsplit(richiesta)
    percorso = unquote(pezzi.path)
    if percorso.startswith("/api/cell/"):
        percorso = percorso.removeprefix("/api/cell/").split("/", 1)[1]
        if percorso == SENZA_QUERY:
            return percorso
    query = "&".join(f"{k}={v}" for k, v in sorted(parse_qsl(pezzi.query)))
    return f"{percorso}?{query}" if query else percorso


def file_cella(cell_id: str) -> str:
    """Il blocco di celle, sotto ``data/``, che contiene ``cell_id``."""
    m = _CELLA.match(cell_id)
    if m is None:
        raise ValueError(f"id di cella non valido: {cell_id!r}")
    aoi, riga, colonna = m[1], int(m[2]), int(m[3])
    return f"celle/{aoi}/{riga // LATO_BLOCCO}_{colonna // LATO_BLOCCO}.json.gz"


@dataclass(slots=True)
class _Nodo:
    figli: dict[str, _Nodo] = field(default_factory=dict)
    foglia: bool = False
    tutto: bool = False
    escluso: bool = False


def _albero(ammessi: Sequence[str], esclusi: Sequence[str]) -> _Nodo:
    radice = _Nodo()
    for percorsi, fuori in ((ammessi, False), (esclusi, True)):
        for percorso in percorsi:
            nodo = radice
            *testa, ultimo = percorso.split(".")
            for parte in testa if ultimo == "**" else [*testa, ultimo]:
                nodo = nodo.figli.setdefault(parte, _Nodo())
            if fuori:
                nodo.escluso = True
            elif ultimo == "**":
                nodo.tutto = True
            else:
                nodo.foglia = True
    return radice


@cache
def _albero_di(ammessi: tuple[str, ...], esclusi: tuple[str, ...]) -> _Nodo:
    return _albero(ammessi, esclusi)


def _visita(valore: Any, nodo: _Nodo, dove: str, percorso: str) -> Any:
    if nodo.tutto:
        return valore
    if not isinstance(valore, dict | list):
        if nodo.foglia or valore is None:
            return valore
        raise CampoNonDichiaratoError(dove, percorso or "(radice)")
    coppie = valore.items() if isinstance(valore, dict) else enumerate(valore)
    tenuti: dict[Any, Any] = {}
    for chiave, figlio in coppie:
        qui = f"{percorso}.{chiave}" if percorso else str(chiave)
        sotto = nodo.figli.get(str(chiave)) or nodo.figli.get("*")
        if sotto is None:
            raise CampoNonDichiaratoError(dove, qui)
        if sotto.escluso:
            # La SPA scorre mappe e liste senza controllare che ci siano.
            if isinstance(figlio, dict | list):
                tenuti[chiave] = type(figlio)()
            continue
        tenuti[chiave] = _visita(figlio, sotto, dove, qui)
    return tenuti if isinstance(valore, dict) else list(tenuti.values())


def filtra(payload: Any, ammessi: Sequence[str], esclusi: Sequence[str], *, dove: str) -> Any:
    """``payload`` con i soli campi ammessi; :class:`CampoNonDichiaratoError` su uno ignoto."""
    return _visita(payload, _albero_di(tuple(ammessi), tuple(esclusi)), dove, "")


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Da(_Rigido):
    """I valori di un parametro presi da una risposta già esportata."""

    da: str
    percorso: str


class Voce(_Rigido):
    richieste: tuple[str, ...] = Field(min_length=1)
    parametri: dict[str, tuple[str | int, ...] | Da] = Field(default_factory=dict)
    ammessi: tuple[str, ...] = ()
    esclusi: tuple[str, ...] = ()
    #: Gli stessi campi di un'altra richiesta.
    campi_come: str | None = None
    #: La sola scheda delle celle sotto Moderato e misurate.
    ridotta: bool = False
    #: Un 404 è una risposta attesa, non un errore dell'esportazione.
    facoltativa: bool = False


class Contratto(_Rigido):
    tetto_mb: int = Field(gt=0)
    zoom_celle: tuple[int, int]
    vietati: tuple[str, ...]
    nazionali: tuple[Voce, ...]
    per_aoi: tuple[Voce, ...]
    per_comune: tuple[Voce, ...]
    per_cella: tuple[Voce, ...]
    lab: tuple[Voce, ...]
    fuori: dict[str, str]

    def voci(self) -> Iterator[Voce]:
        for sezione in (self.nazionali, self.per_aoi, self.per_comune, self.per_cella, self.lab):
            yield from sezione

    def campi(self, voce: Voce) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Ammessi ed esclusi di ``voce``, seguendo ``campi_come``."""
        if voce.campi_come is None:
            return voce.ammessi, voce.esclusi
        altra = next(v for v in self.voci() if voce.campi_come in v.richieste)
        return altra.ammessi, altra.esclusi

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        viste = [r for v in self.voci() for r in v.richieste]
        if len(viste) != len(set(viste)):
            raise ValueError("una richiesta compare due volte")
        for voce in self.voci():
            if (voce.campi_come is None) != bool(voce.ammessi):
                raise ValueError(f"{voce.richieste[0]}: servono `ammessi` oppure `campi_come`")
            if voce.campi_come is not None and voce.campi_come not in viste:
                raise ValueError(f"{voce.richieste[0]}: {voce.campi_come} non esiste")
        return self


@cache
def carica_contratto() -> Contratto:
    testo = resources.files("limen.config").joinpath("demo_export.yaml").read_text("utf-8")
    return Contratto.model_validate(yaml.safe_load(testo))
