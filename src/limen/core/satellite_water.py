"""L'acqua vista da Copernicus GFM attorno a un evento: classi, conti, colori. Puro.

GFM segna l'acqua che Sentinel-1 vede dove di solito non c'è, e dichiara dove il
radar non può giudicare: città, boschi, pendii. Un punto non giudicabile **non è
asciutto**, e tiene il grigio di «non misurato». Le classi sono in ordine: dove due
scene guardano lo stesso punto vale la più alta, quindi «non osservabile» resta
solo dove nessuna scena ha potuto dire niente.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import numpy as np

from limen.core.eventi import attribuzione
from limen.core.models.hazard import HazardType
from limen.core.satellite_images import Acqua, AcquaVista, ConfigFoto, ore_dall_evento

if TYPE_CHECKING:
    from numpy.typing import NDArray

NON_OSSERVABILE, ASCIUTTO, ABITUALE, ALLAGATO = 0, 1, 2, 3
#: «Nessun dato» nei tre raster di GFM.
VUOTO = 255


@dataclass(frozen=True, slots=True)
class Scena:
    """Un prodotto GFM: gli indirizzi dei tre raster di una scena su una tessera."""

    id: str
    quando: datetime
    piena: str
    esclusione: str
    acqua: str


def passaggi(scene: Iterable[Scena], minuti: float) -> list[list[Scena]]:
    """Le scene dello stesso passaggio insieme, dal passaggio più vicino all'evento."""
    gruppi: list[list[Scena]] = []
    for s in sorted(scene, key=lambda s: (s.quando, s.id)):
        if gruppi and s.quando - gruppi[-1][-1].quando <= timedelta(minutes=minuti):
            gruppi[-1].append(s)
        else:
            gruppi.append([s])
    return gruppi


def quota_ripresa(esclusioni: Sequence[NDArray[np.uint8]]) -> float:
    """La parte dell'area che almeno una scena ha ripreso.

    Lo dice la maschera di esclusione, vuota solo fuori scena. Il raster
    dell'allagato è vuoto anche sul mare: sulla costa farebbe scartare ogni passaggio.
    """
    viste = np.zeros(esclusioni[0].shape, dtype=bool)
    for e in esclusioni:
        viste |= e != VUOTO
    return float(viste.mean())


def classifica(
    piena: NDArray[np.uint8], esclusione: NDArray[np.uint8], acqua: NDArray[np.uint8]
) -> NDArray[np.uint8]:
    """Le classi di una scena. Un dato che manca non si giudica, tranne il mare: lì
    GFM non scrive l'allagato, ma la scena c'è e l'acqua è quella di sempre."""
    di_norma = (acqua != 0) & (acqua != VUOTO)
    giudicabile = (esclusione == 0) & (acqua != VUOTO) & ((piena != VUOTO) | di_norma)
    classi = np.full(piena.shape, NON_OSSERVABILE, dtype="uint8")
    classi[giudicabile] = ASCIUTTO
    classi[giudicabile & di_norma] = ABITUALE
    classi[giudicabile & (piena == 1)] = ALLAGATO
    return classi


def unisci(classi: Sequence[NDArray[np.uint8]]) -> NDArray[np.uint8]:
    fuori: NDArray[np.uint8] = np.maximum.reduce(list(classi))
    return fuori


def colora(classi: NDArray[np.uint8], cfg: AcquaVista) -> NDArray[np.uint8]:
    """L'immagine RGBA (bande, righe, colonne) con un colore per classe."""
    c = cfg.colori
    tavola = np.array(
        [x.rgba for x in (c.non_osservabile, c.asciutto, c.abituale, c.allagato)], dtype="uint8"
    )
    fuori: NDArray[np.uint8] = np.moveaxis(tavola[classi], -1, 0)
    return fuori


def scheda(
    classi: NDArray[np.uint8], file: str, quando: datetime, evento: datetime, cfg: ConfigFoto
) -> Acqua:
    """I numeri di ciò che si è visto. L'allagato è un minimo: vale solo dove si giudica."""
    km2 = cfg.area.lato_km**2 / classi.size
    allagati, abituali, asciutti = (
        int((classi == c).sum()) for c in (ALLAGATO, ABITUALE, ASCIUTTO)
    )
    # Il mare e i laghi non contano: metà golfo non rende giudicabile la città.
    terra = classi.size - abituali
    quota = (allagati + asciutti) / terra if terra else 0.0
    basta = quota >= cfg.acqua.osservabile_min
    return Acqua(
        status="observed" if basta else "not_observable",
        file=file,
        satellite="Sentinel-1",
        acquired_at=quando,
        hours_from_event=ore_dall_evento(quando, evento),
        # Zero km² con meno di metà area giudicabile sembrerebbe «nessun allagamento».
        flood_km2=_km2(allagati * km2) if basta or allagati else None,
        permanent_km2=_km2(abituali * km2),
        observable_pct=round(100 * quota, 1),
        attribution=attribuzione(HazardType.FLOOD.value, quando.year),
    )


def _km2(valore: float) -> float:
    """Due decimali, ma ciò che si è visto non si arrotonda a zero."""
    return max(round(valore, 2), 0.01) if valore else 0.0
