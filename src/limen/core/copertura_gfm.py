"""Quanto vede davvero Copernicus GFM sui casi EMS già usati (#1071). Puro.

GFM pubblica l'acqua vista da Sentinel-1. Prima di usarla come riferimento si
chiede, per ogni prodotto EMS: c'è un passaggio vicino nel tempo? riprende
l'area? quanta ne può giudicare la maschera di esclusione? E l'etichetta EMS è
indipendente, o è disegnata sulla stessa immagine?

Tre regole:

* l'impronta di una scena dice dove il satellite ha guardato, non dove GFM sa
  rispondere: conta la quota **osservabile**, misurata sui raster;
* un pixel escluso o fuori scena è «non osservabile», mai asciutto;
* un'etichetta EMS tratta dalla stessa scena non prova niente di indipendente.
"""

from __future__ import annotations

import gzip
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import shapely
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pyproj import Transformer

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

SNAPSHOT = Path(__file__).resolve().parents[1] / "data" / "casi" / "gfm-ems" / "snapshot.json.gz"

#: Criteri di lettura, fissati prima di misurare la quota osservabile di tutte le
#: aree. Non entrano in nessun punteggio.
MAX_SCARTO = timedelta(hours=24)
MIN_RIPRESA = 0.90
MIN_OSSERVABILE = 0.50
#: Sotto questo scarto, un'etichetta EMS da Sentinel-1 viene dallo stesso passaggio.
STESSA_SCENA = timedelta(minutes=5)
#: Un prodotto uscito mesi dopo è un riprocessamento: non dice il ritardo operativo.
RIPROCESSATO = timedelta(days=30)

Referenza = Literal["indipendente", "stessa scena", "non verificabile"]


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Item(_Rigido):
    id: str
    pubblicato: AwareDatetime
    versione: str
    estensione: bool
    esclusione: bool
    acqua: bool


class Scena(_Rigido):
    satellite: str
    orbita: int
    inizio: AwareDatetime
    impronta: list[tuple[float, float]]
    item: list[Item]


class Prodotto(_Rigido):
    tipo: str
    numero: int
    sensore: str | None
    acquisito: AwareDatetime | None
    consegnato: AwareDatetime | None
    evento_osservato: bool


class FinestraRaster(_Rigido):
    file: str
    sha256: str


class Misura(_Rigido):
    """I pixel da 20 m dell'area per un passaggio: totali, ripresi, osservabili, allagati."""

    orbita: int
    pixel: int = Field(gt=0)
    visti: int
    osservabili: int
    piena: int
    finestre: list[FinestraRaster]


class Area(_Rigido):
    numero: int
    nome: str
    perimetro: str
    prodotti: list[Prodotto]
    misure: list[Misura]


class Evento(_Rigido):
    codice: str
    luogo: str
    aree: list[Area]
    scene: list[Scena]


class Snapshot(_Rigido):
    formato: Literal[1]
    versione: int
    raccolto: str
    fonti: list[str]
    condizioni: str
    attribuzione: str
    eventi: list[Evento]


@dataclass(frozen=True, slots=True)
class Passaggio:
    satellite: str
    orbita: int
    inizio: AwareDatetime
    ripresa: float
    pubblicato: AwareDatetime
    completo: bool
    """Ogni item ha estensione, maschera di esclusione e acqua di riferimento."""
    item: tuple[str, ...]

    @property
    def orbita_relativa(self) -> int | None:
        scarto = {"S1A": 73, "S1B": 27, "S1C": 172}.get(self.satellite)
        return None if scarto is None else (self.orbita - scarto) % 175 + 1

    @property
    def ritardo(self) -> timedelta | None:
        """Dall'immagine alla pubblicazione; ``None`` se è un riprocessamento."""
        attesa = self.pubblicato - self.inizio
        return None if attesa > RIPROCESSATO else attesa


@dataclass(frozen=True, slots=True)
class Riga:
    evento: str
    area: Area
    prodotto: Prodotto
    passaggio: Passaggio | None
    scarto: timedelta | None
    referenza: Referenza
    osservabile: float | None
    esclusa: str | None
    """Il motivo per cui la coppia non serve; ``None`` se è utilizzabile."""


def carica(percorso: Path = SNAPSHOT) -> Snapshot:
    return Snapshot.model_validate_json(gzip.decompress(percorso.read_bytes()))


_A_METRI = Transformer.from_crs(4326, 3035, always_xy=True)


def _metrico(g: shapely.Geometry) -> shapely.Geometry:
    return shapely.transform(g, lambda x, y: _A_METRI.transform(x, y), interleaved=False)


def area_km2(area: Area) -> float:
    return float(_metrico(shapely.from_wkt(area.perimetro)).area) / 1e6


def passaggi(area: Area, scene: Sequence[Scena]) -> list[Passaggio]:
    """I passaggi che toccano l'area, ognuno con la quota che ne riprende."""
    perimetro = _metrico(shapely.from_wkt(area.perimetro))
    per_orbita: dict[tuple[str, int], list[tuple[Scena, shapely.Geometry]]] = defaultdict(list)
    for s in scene:
        comune = perimetro.intersection(_metrico(shapely.Polygon(s.impronta)))
        if comune.area > 0:
            per_orbita[s.satellite, s.orbita].append((s, comune))
    out = []
    for (satellite, orbita), pezzi in per_orbita.items():
        item = [i for s, _ in pezzi for i in s.item]
        out.append(
            Passaggio(
                satellite,
                orbita,
                min(s.inizio for s, _ in pezzi),
                shapely.union_all([g for _, g in pezzi]).area / perimetro.area,
                max(i.pubblicato for i in item),
                all(i.estensione and i.esclusione and i.acqua for i in item),
                tuple(sorted({i.id for i in item})),
            )
        )
    return sorted(out, key=lambda p: p.inizio)


def _scegli(trovati: Sequence[Passaggio], quando: AwareDatetime) -> Passaggio | None:
    """Il più vicino fra quelli che bastano; se nessuno basta, quello che manca di meno."""
    if not trovati:
        return None
    vicini = [p for p in trovati if abs(p.inizio - quando) <= MAX_SCARTO]
    pieni = [p for p in vicini if p.ripresa >= MIN_RIPRESA]
    if pieni:
        return min(pieni, key=lambda p: abs(p.inizio - quando))
    if vicini:
        return max(vicini, key=lambda p: p.ripresa)
    return min(trovati, key=lambda p: abs(p.inizio - quando))


def _percento(x: float) -> str:
    return f"{100 * x:.0f}%"


def _riga(evento: str, area: Area, p: Prodotto, trovati: Sequence[Passaggio]) -> Riga:
    def esclusa(motivo: str) -> Riga:
        return Riga(evento, area, p, None, None, "non verificabile", None, motivo)

    if not p.evento_osservato:
        return esclusa("EMS non ha disegnato l'allagamento")
    if p.acquisito is None or p.sensore is None:
        return esclusa("immagine EMS senza sensore o senza ora")
    if p.sensore == "aerial":
        return esclusa("foto aerea con il giorno ma senza l'ora")
    scelto = _scegli(trovati, p.acquisito)
    if scelto is None:
        return esclusa("nessun passaggio GFM sull'area")
    scarto = scelto.inizio - p.acquisito
    stessa = p.sensore == "Sentinel-1" and abs(scarto) <= STESSA_SCENA
    misura = next((m for m in area.misure if m.orbita == scelto.orbita), None)
    osservabile = misura.osservabili / misura.pixel if misura else None
    motivo: str | None = None
    if stessa:
        motivo = "l'etichetta EMS viene dalla stessa immagine"
    elif abs(scarto) > MAX_SCARTO:
        motivo = f"passaggio più vicino a {abs(scarto) / timedelta(hours=1):.0f} ore"
    elif scelto.ripresa < MIN_RIPRESA:
        motivo = f"area ripresa solo al {_percento(scelto.ripresa)}"
    elif not scelto.completo:
        motivo = "manca una maschera di GFM"
    elif osservabile is None:
        motivo = "quota osservabile non misurata"
    elif osservabile < MIN_OSSERVABILE:
        motivo = f"osservabile solo al {_percento(osservabile)}"
    referenza: Referenza = "stessa scena" if stessa else "indipendente"
    return Riga(evento, area, p, scelto, scarto, referenza, osservabile, motivo)


def confronta(s: Snapshot) -> list[Riga]:
    """Una riga per ogni prodotto EMS, utilizzabile o esclusa con il suo motivo."""
    out = []
    for e in s.eventi:
        for a in e.aree:
            trovati = passaggi(a, e.scene)
            out += [_riga(e.codice, a, p, trovati) for p in a.prodotti]
    return out


def esito_evento(righe: Sequence[Riga]) -> tuple[str, str]:
    """GO, NO-GO o INCONCLUSIVE per un evento, con il motivo."""
    buone = [r for r in righe if r.esclusa is None]
    if buone:
        aree = sorted({r.area.nome for r in buone})
        return "GO", f"coppie indipendenti utilizzabili: {len(buone)} ({', '.join(aree)})"
    cieche = [r for r in righe if r.osservabile is not None and r.referenza == "indipendente"]
    if cieche and all((r.osservabile or 0.0) < MIN_OSSERVABILE for r in cieche):
        return "NO-GO", "GFM esclude più di metà di ogni area con un'etichetta indipendente"
    return "INCONCLUSIVE", "nessuna coppia indipendente misurabile"


def esito(per_evento: Sequence[str]) -> str:
    """GO solo se la maggioranza degli eventi lo è; il GO vale come riferimento osservativo."""
    if 2 * sum(1 for e in per_evento if e == "GO") > len(per_evento):
        return "GO"
    return "NO-GO" if per_evento and all(e == "NO-GO" for e in per_evento) else "INCONCLUSIVE"


def conta(
    pezzi: Sequence[tuple[NDArray[np.uint8], NDArray[np.uint8]]], dentro: NDArray[np.bool_]
) -> tuple[int, int, int, int]:
    """(pixel, visti, osservabili, allagati) di un'area, da più scene sulla stessa griglia.

    Ogni pezzo è (estensione, esclusione). 255 è «nessun dato»; un pixel è
    osservabile se almeno una scena lo vede e non lo esclude.
    """
    visti, osservabili, piena = (dentro & False for _ in range(3))
    for estensione, esclusione in pezzi:
        vista = dentro & (estensione != 255)
        buona = vista & (esclusione == 0)
        visti = visti | vista
        osservabili = osservabili | buona
        piena = piena | (buona & (estensione == 1))
    return int(dentro.sum()), int(visti.sum()), int(osservabili.sum()), int(piena.sum())
