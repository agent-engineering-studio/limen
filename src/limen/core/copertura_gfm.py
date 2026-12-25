"""Quanto vede davvero Copernicus GFM sui casi EMS già usati (#1071). Puro.

GFM pubblica l'acqua vista da Sentinel-1. Prima di usarla come riferimento si
chiede, per ogni prodotto EMS: c'è un passaggio vicino nel tempo? riprende
l'area? quanta ne può giudicare la maschera di esclusione? E l'etichetta EMS è
indipendente, o è disegnata sulla stessa immagine?

Quattro regole:

* l'impronta di una scena dice dove il satellite ha guardato, non dove GFM sa
  rispondere: conta la quota **osservabile**, misurata sui raster;
* un pixel escluso o fuori scena è «non osservabile», mai asciutto;
* si misura il perimetro di **quel** prodotto EMS, che può essere una piccola parte
  dell'area dell'attivazione;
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

#: Criteri di lettura. Non entrano in nessun punteggio.
MAX_SCARTO = timedelta(hours=24)
MIN_RIPRESA = 0.90
MIN_OSSERVABILE = 0.50
#: Sotto questo scarto, un'etichetta EMS da Sentinel-1 viene dallo stesso passaggio.
STESSA_SCENA = timedelta(minutes=5)
#: Un prodotto uscito mesi dopo è un riprocessamento: non dice il ritardo operativo.
RIPROCESSATO = timedelta(days=30)

#: Ciò che EMS conta come acqua; una frana o una colata non lo è.
FENOMENI_ACQUA = frozenset({"Flooded area", "Flood trace"})
NON_MISURATA = "quota osservabile non misurata"
STESSA_IMMAGINE = "l'etichetta EMS viene dalla stessa immagine"

Referenza = Literal["indipendente", "stessa scena", "non verificabile"]


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Item(_Rigido):
    id: str
    elaborato: AwareDatetime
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


class Immagine(_Rigido):
    sensore: str
    acquisita: AwareDatetime


class Raster(_Rigido):
    file: str
    sha256: str


class FinestraItem(_Rigido):
    """I tre ritagli di un item GFM: allagato, esclusione, acqua di riferimento."""

    item: str
    piena: Raster
    esclusione: Raster
    acqua: Raster


class Misura(_Rigido):
    """I pixel da 20 m del perimetro, per un passaggio."""

    orbita: int
    pixel: int = Field(gt=0)
    visti: int
    osservabili: int
    permanente: int
    allagati: int
    finestre: list[FinestraItem]

    @property
    def quota_osservabile(self) -> float:
        return self.osservabili / self.pixel


class Prodotto(_Rigido):
    """Un prodotto EMS su una sua area, con il perimetro che ha davvero analizzato."""

    area: int
    nome: str
    tipo: str
    numero: int
    immagini: list[Immagine]
    consegnato: AwareDatetime | None
    perimetro: str
    disegnato: bool
    fenomeni: list[str]
    misura: Misura | None


class Evento(_Rigido):
    codice: str
    luogo: str
    prodotti: list[Prodotto]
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
    elaborato: AwareDatetime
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


def area_km2(p: Prodotto) -> float:
    return float(_metrico(shapely.from_wkt(p.perimetro)).area) / 1e6


def passaggi(prodotto: Prodotto, scene: Sequence[Scena]) -> list[Passaggio]:
    """I passaggi che toccano il perimetro, ognuno con la quota che ne riprende."""
    perimetro = _metrico(shapely.from_wkt(prodotto.perimetro))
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
                max(i.elaborato for i in item),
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


def valuta(evento: Evento, p: Prodotto) -> Riga:
    def esclusa(motivo: str) -> Riga:
        return Riga(evento.codice, p, None, None, "non verificabile", None, motivo)

    if not p.disegnato:
        return esclusa("EMS non ha disegnato l'evento")
    if not FENOMENI_ACQUA & set(p.fenomeni):
        return esclusa("EMS ha mappato frane o colate, non un allagamento")
    if not p.immagini:
        return esclusa("nessuna immagine EMS dichiarata")
    if any(i.sensore == "aerial" for i in p.immagini):
        return esclusa("una foto aerea ha il giorno ma non l'ora")
    trovati = passaggi(p, evento.scene)
    # Con più immagini conta la più lontana dal passaggio: i poligoni non dicono da quale vengono.
    scelto = _scegli(trovati, p.immagini[0].acquisita)
    if scelto is None:
        return esclusa("nessun passaggio GFM sull'area")
    scarto = max((scelto.inizio - i.acquisita for i in p.immagini), key=abs)
    stessa = any(
        i.sensore == "Sentinel-1" and abs(scelto.inizio - i.acquisita) <= STESSA_SCENA
        for i in p.immagini
    )
    misura = p.misura if p.misura and p.misura.orbita == scelto.orbita else None
    osservabile = misura.quota_osservabile if misura else None
    motivo: str | None = None
    if stessa:
        motivo = STESSA_IMMAGINE
    elif abs(scarto) > MAX_SCARTO:
        motivo = f"passaggio più vicino a {abs(scarto) / timedelta(hours=1):.0f} ore"
    elif scelto.ripresa < MIN_RIPRESA:
        motivo = f"area ripresa solo al {_percento(scelto.ripresa)}"
    elif not scelto.completo:
        motivo = "manca una maschera di GFM"
    elif osservabile is None:
        motivo = NON_MISURATA
    elif osservabile < MIN_OSSERVABILE:
        motivo = f"osservabile solo al {_percento(osservabile)}"
    referenza: Referenza = "stessa scena" if stessa else "indipendente"
    return Riga(evento.codice, p, scelto, scarto, referenza, osservabile, motivo)


def confronta(s: Snapshot) -> list[Riga]:
    """Una riga per ogni prodotto EMS, utilizzabile o esclusa con il suo motivo."""
    return [valuta(e, p) for e in s.eventi for p in e.prodotti]


def esito_evento(righe: Sequence[Riga]) -> tuple[str, str]:
    """GO, NO-GO o INCONCLUSIVE per un evento, con il motivo."""
    buone = [r for r in righe if r.esclusa is None]
    if buone:
        aree = sorted({r.prodotto.nome for r in buone})
        return "GO", f"coppie indipendenti utilizzabili: {len(buone)} ({', '.join(aree)})"
    cieche = [r for r in righe if r.osservabile is not None and r.referenza == "indipendente"]
    if cieche and all((r.osservabile or 0.0) < MIN_OSSERVABILE for r in cieche):
        return "NO-GO", "GFM esclude più di metà di ogni area con un'etichetta indipendente"
    return "INCONCLUSIVE", "nessuna coppia indipendente misurabile"


def esito(per_evento: Sequence[str]) -> str:
    """GO o NO-GO solo se tutti gli eventi concordano, altrimenti INCONCLUSIVE."""
    return per_evento[0] if per_evento and len(set(per_evento)) == 1 else "INCONCLUSIVE"


def conta(
    pezzi: Sequence[tuple[NDArray[np.uint8], NDArray[np.uint8], NDArray[np.uint8]]],
    dentro: NDArray[np.bool_],
) -> tuple[int, int, int, int, int]:
    """(pixel, visti, osservabili, acqua permanente, allagati) di un perimetro.

    Ogni pezzo è (allagato, esclusione, acqua di riferimento) di una scena, sulla
    stessa griglia. 255 è «nessun dato». Un pixel è osservabile se almeno una scena
    lo vede, non lo esclude e non è acqua già di norma: lì GFM può dire «allagato».
    """
    visti, osservabili, permanente, allagati = (dentro & False for _ in range(4))
    for piena, esclusione, acqua in pezzi:
        vista = dentro & (piena != 255)
        giudicabile = vista & (esclusione == 0)
        di_norma = giudicabile & (acqua != 0)
        visti = visti | vista
        permanente = permanente | di_norma
        osservabili = osservabili | (giudicabile & ~di_norma)
        allagati = allagati | (giudicabile & (piena == 1))
    conti = (dentro, visti, osservabili, permanente, allagati)
    pixel, v, o, p, a = (int(c.sum()) for c in conti)
    return pixel, v, o, p, a
