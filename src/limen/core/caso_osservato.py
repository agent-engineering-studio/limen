"""Un caso di piena congelato: osservazioni, provenienza e copertura (#1075). Puro.

Legge uno snapshot di ``limen/data/casi/<caso>/`` senza rete né database: le
risposte originali delle fonti (``grezzi/*.json.gz``) e un ``manifest.json`` con
finestra, licenza, stazioni e impronte. Le osservazioni si ricavano sempre dai
grezzi, così la trasformazione è ripetibile e un file cambiato si scopre.

Regole:

* un passo senza lettura è un buco, mai uno zero e mai un valore interpolato;
* livello (cm sullo zero della stazione) e portata (m³/s) non si mescolano;
* due canali con la stessa origine sono **una** misura: le divergenze si contano;
* ``registrata`` è l'ora in cui il canale dice di aver scritto il dato. Senza,
  non si può dire se la lettura era disponibile a una certa ora.
"""

from __future__ import annotations

import gzip
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

CASI = Path(__file__).resolve().parents[1] / "data" / "casi"

#: L'unità di ogni variabile: un livello in m³/s è un errore di lettura, non un dato.
UNITA = {"livello": "cm", "portata": "m³/s", "pioggia": "mm"}
_HUB = {"water-level": "livello", "flow-rate": "portata", "precipitation": "pioggia"}
_FUSI = {"CEST": timezone(timedelta(hours=2)), "CET": timezone(timedelta(hours=1))}

Variabile = Literal["livello", "portata", "pioggia"]
Canale = Literal["provincia", "hub"]
Chiave = tuple[str, str]


class CasoNonIntegroError(RuntimeError):
    """Un file dello snapshot non è quello descritto dal manifest."""


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Finestra(_Rigido):
    inizio: AwareDatetime
    fine: AwareDatetime  # esclusa

    def contiene(self, t: datetime) -> bool:
        return self.inizio <= t < self.fine


class Stazione(_Rigido):
    nome: str
    lon: float
    lat: float
    quota_m: float | None = None


class Grezzo(_Rigido):
    """Una risposta originale, com'è arrivata; l'impronta è del contenuto non compresso."""

    file: str
    canale: Canale
    url: str
    scaricato: AwareDatetime
    byte: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    #: Il portale provinciale non li scrive nella risposta; l'Hub sì.
    stazione: str | None = None
    variabile: Variabile | None = None

    @model_validator(mode="after")
    def _provincia_dichiarata(self) -> Self:
        if self.canale == "provincia" and (self.stazione is None or self.variabile is None):
            raise ValueError(f"{self.file}: servono stazione e variabile")
        return self


class Serie(_Rigido):
    stazione: str
    variabile: Variabile
    passo_minuti: int = Field(gt=0)
    #: ``contatore``: la fonte dà il totale da un azzeramento, non la quantità del passo.
    accumulo: Literal["intervallo", "contatore"] | None = None


class Manifest(_Rigido):
    formato: Literal[1]
    caso: str
    titolo: str
    versione: int = Field(gt=0)
    finestra: Finestra
    cutoff_esempio: AwareDatetime
    licenza: str
    fonti_licenza: list[str]
    attribuzione: str
    origine: str
    stazioni: dict[str, Stazione]
    serie: list[Serie]
    grezzi: list[Grezzo]
    trasformazioni: list[str]
    maschera_qualita: str
    impatto_indipendente: str
    previsioni_emesse: list[str]
    limiti: list[str]


@dataclass(frozen=True, slots=True)
class Osservazione:
    stazione: str
    variabile: str
    istante: datetime
    valore: float | None
    canali: tuple[Canale, ...]
    registrata: datetime | None = None


@dataclass(frozen=True, slots=True)
class Copertura:
    attese: int
    presenti: int
    buchi: tuple[tuple[datetime, int], ...]
    """Ogni buco: il primo passo mancante e quanti ne mancano di fila."""


@dataclass(frozen=True, slots=True)
class Doppioni:
    """Righe ripetute nello **stesso** canale: identiche, o con valori che si contraddicono."""

    uguali: int = 0
    divergenti: int = 0


@dataclass(frozen=True, slots=True)
class Confronto:
    comuni: int
    diverse: int
    scarto_massimo: float


@dataclass(frozen=True, slots=True)
class SerieLetta:
    serie: Serie
    osservazioni: tuple[Osservazione, ...]
    copertura: Copertura
    doppioni: Doppioni
    confronto: Confronto | None
    """Provincia contro Hub sugli istanti comuni; ``None`` se c'è un canale solo."""


def _numero(valore: Any) -> float | None:
    return None if valore is None else float(valore)


def leggi_provincia(
    righe: Iterable[Mapping[str, Any]], stazione: str, variabile: str
) -> list[Osservazione]:
    """Le righe ``{"DATE": "2021-08-04T00:10:00CEST", "VALUE": 8.66}`` del portale."""
    out = []
    for r in righe:
        testo = str(r["DATE"])
        ora, fuso = testo[:19], testo[19:]
        istante = datetime.fromisoformat(ora).replace(tzinfo=_FUSI[fuso]).astimezone(UTC)
        out.append(Osservazione(stazione, variabile, istante, _numero(r["VALUE"]), ("provincia",)))
    return out


def leggi_hub(
    righe: Iterable[Mapping[str, Any]], passi: Mapping[Chiave, int]
) -> list[Osservazione]:
    """Le righe dell'Open Data Hub delle serie chieste, al loro passo.

    Nello stesso tipo «precipitation» l'Hub mette anche totali giornalieri: sommarli
    alle letture da 5 minuti raddoppierebbe la pioggia.
    """
    out = []
    for r in righe:
        variabile = _HUB[str(r["tname"])]
        chiave = (str(r["scode"]), variabile)
        if passi.get(chiave) != int(r["mperiod"]) // 60:
            continue
        if r["tunit"] != UNITA[variabile]:
            raise CasoNonIntegroError(f"{chiave}: unità {r['tunit']!r}, attesa {UNITA[variabile]}")
        out.append(
            Osservazione(
                *chiave,
                datetime.strptime(str(r["mvalidtime"]), "%Y-%m-%d %H:%M:%S.%f%z"),
                _numero(r["mvalue"]),
                ("hub",),
                datetime.strptime(str(r["mtransactiontime"]), "%Y-%m-%d %H:%M:%S.%f%z"),
            )
        )
    return out


def senza_doppioni(osservazioni: Sequence[Osservazione]) -> tuple[list[Osservazione], Doppioni]:
    """La prima riga di ogni istante, e quante altre c'erano: uguali o in contraddizione."""
    per_istante: dict[datetime, Osservazione] = {}
    uguali = divergenti = 0
    for o in osservazioni:
        prima = per_istante.setdefault(o.istante, o)
        if prima is o:
            continue
        if prima.valore == o.valore:
            uguali += 1
        else:
            divergenti += 1
    return list(per_istante.values()), Doppioni(uguali, divergenti)


def unisci(
    provincia: Sequence[Osservazione], hub: Sequence[Osservazione]
) -> tuple[list[Osservazione], Confronto | None]:
    """Una lettura per istante, da canali già senza doppioni.

    Vale quella provinciale: è l'origine, l'Hub la ripubblica.
    """
    per_istante = {o.istante: o for o in hub}
    prime = {o.istante for o in provincia}
    out: list[Osservazione] = []
    comuni = diverse = 0
    scarto = 0.0
    for o in provincia:
        gemella = per_istante.get(o.istante)
        if gemella is None:
            out.append(o)
            continue
        comuni += 1
        if gemella.valore != o.valore:
            diverse += 1
            if gemella.valore is not None and o.valore is not None:
                scarto = max(scarto, abs(gemella.valore - o.valore))
        out.append(replace(o, canali=("provincia", "hub"), registrata=gemella.registrata))
    out += [o for o in hub if o.istante not in prime]
    out.sort(key=lambda o: o.istante)
    return out, Confronto(comuni, diverse, scarto) if provincia and hub else None


def dal_contatore(osservazioni: Sequence[Osservazione]) -> list[Osservazione]:
    """Da un totale progressivo, su una griglia completa, alla quantità di ogni passo.

    Dopo un azzeramento la quantità è quella segnata dal contatore. Dopo un buco
    non si sa in quale passo è caduta: resta ``None``, non si spalma.
    """
    out: list[Osservazione] = []
    prima: float | None = None
    for o in osservazioni:
        valore: float | None = None
        if o.valore is not None and prima is not None:
            valore = o.valore - prima if o.valore >= prima else o.valore
        out.append(replace(o, valore=valore))
        prima = o.valore
    return out


def _passi(finestra: Finestra, minuti: int) -> list[datetime]:
    passo = timedelta(minutes=minuti)
    return [
        finestra.inizio + passo * k for k in range(int((finestra.fine - finestra.inizio) / passo))
    ]


def griglia(
    osservazioni: Sequence[Osservazione], serie: Serie, finestra: Finestra
) -> list[Osservazione]:
    """Un'osservazione per ogni passo della finestra: dove manca, ``valore=None``."""
    per_istante = {o.istante: o for o in osservazioni}
    return [
        per_istante.get(t) or Osservazione(serie.stazione, serie.variabile, t, None, ())
        for t in _passi(finestra, serie.passo_minuti)
    ]


def copertura(tutte: Sequence[Osservazione]) -> Copertura:
    """Letture presenti e buchi di una griglia completa."""
    buchi: list[tuple[datetime, int]] = []
    aperto = False
    for o in tutte:
        if o.valore is not None:
            aperto = False
        elif aperto:
            buchi[-1] = (buchi[-1][0], buchi[-1][1] + 1)
        else:
            buchi.append((o.istante, 1))
            aperto = True
    presenti = sum(1 for o in tutte if o.valore is not None)
    return Copertura(len(tutte), presenti, tuple(buchi))


def disponibilita(osservazioni: Iterable[Osservazione], cutoff: datetime) -> dict[str, int]:
    """Le letture misurate fino al ``cutoff``: utilizzabili allora, tardive, ignote, mancanti."""
    conti = {"utilizzabili": 0, "tardive": 0, "ignote": 0, "mancanti": 0}
    for o in osservazioni:
        if o.istante > cutoff:
            continue
        if o.valore is None:
            conti["mancanti"] += 1
        elif o.registrata is None:
            conti["ignote"] += 1
        else:
            conti["utilizzabili" if o.registrata <= cutoff else "tardive"] += 1
    return conti


def somma_oraria(
    osservazioni: Sequence[Osservazione], finestra: Finestra
) -> list[tuple[datetime, float | None]]:
    """La pioggia di ogni ora; ``None`` se anche un solo passo dell'ora manca."""
    out = []
    for ora in _passi(finestra, 60):
        dentro = [o.valore for o in osservazioni if ora <= o.istante < ora + timedelta(hours=1)]
        noti = [v for v in dentro if v is not None]
        out.append((ora, sum(noti) if dentro and len(noti) == len(dentro) else None))
    return out


def massimo(osservazioni: Iterable[Osservazione]) -> Osservazione | None:
    noti = [o for o in osservazioni if o.valore is not None]
    return max(noti, key=lambda o: (o.valore or 0.0, -o.istante.timestamp())) if noti else None


def carica_manifest(cartella: Path) -> Manifest:
    return Manifest.model_validate_json((cartella / "manifest.json").read_text(encoding="utf-8"))


def _grezzo(cartella: Path, g: Grezzo) -> Any:
    contenuto = gzip.decompress((cartella / "grezzi" / g.file).read_bytes())
    if len(contenuto) != g.byte or hashlib.sha256(contenuto).hexdigest() != g.sha256:
        raise CasoNonIntegroError(f"{g.file}: il contenuto non è quello del manifest")
    return json.loads(contenuto)


def leggi_caso(cartella: Path) -> tuple[Manifest, dict[Chiave, SerieLetta]]:
    """Lo snapshot verificato e le sue serie, complete dei buchi."""
    m = carica_manifest(cartella)
    passi = {(s.stazione, str(s.variabile)): s.passo_minuti for s in m.serie}
    provincia: dict[Chiave, list[Osservazione]] = {k: [] for k in passi}
    hub: dict[Chiave, list[Osservazione]] = {k: [] for k in passi}
    for g in m.grezzi:
        dati = _grezzo(cartella, g)
        if g.canale == "hub":
            for o in leggi_hub(dati["data"], passi):
                hub[o.stazione, o.variabile].append(o)
        else:
            assert g.stazione is not None and g.variabile is not None
            provincia[g.stazione, g.variabile] += leggi_provincia(dati, g.stazione, g.variabile)
    out: dict[Chiave, SerieLetta] = {}
    for s in m.serie:
        k = (s.stazione, str(s.variabile))
        prov, d1 = senza_doppioni([o for o in provincia[k] if m.finestra.contiene(o.istante)])
        dall_hub, d2 = senza_doppioni([o for o in hub[k] if m.finestra.contiene(o.istante)])
        unite, confronto = unisci(prov, dall_hub)
        tutte = griglia(unite, s, m.finestra)
        if s.accumulo == "contatore":
            tutte = dal_contatore(tutte)
        doppioni = Doppioni(d1.uguali + d2.uguali, d1.divergenti + d2.divergenti)
        out[k] = SerieLetta(s, tuple(tutte), copertura(tutte), doppioni, confronto)
    return m, out
