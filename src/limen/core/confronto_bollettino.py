"""Un evento accanto alle due previsioni del giorno prima: Limen e il bollettino DPC (#1054).

Puro: niente rete e niente database. Il confronto vale solo fra previsioni uscite
prima che il giorno dell'evento cominciasse. Ciò che manca resta ``None``: non è
mai «nessuna allerta».
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from limen.core.models.hazard import HazardType

if TYPE_CHECKING:
    from dpc_radar.bulletins import Bulletin, Zone

ROMA = ZoneInfo("Europe/Rome")


@dataclass(frozen=True, slots=True)
class PrevisioneComune:
    """La previsione a +24 h di Limen per un comune e un giorno, come fu scritta."""

    istat: str
    nome: str
    lon: float | None
    lat: float | None
    valore: float | None
    soglia: float | None
    avviso: bool | None
    calcolata: datetime | None
    #: La versione dei parametri della regola; ``None`` = quella di base.
    versione: int | None = None
    regione: str | None = None


def giorno_italiano(quando: datetime) -> date:
    return quando.astimezone(ROMA).date()


def livello(hazard: HazardType, zona: Zone) -> int | None:
    """Il livello del bollettino che parla di quel pericolo; ``None`` se non lo copre.

    Le frane stanno nel rischio idrogeologico. Per gli allagamenti valgono il
    rischio idraulico (i fiumi) e quello idrogeologico (il reticolo minore).
    """
    if hazard is HazardType.LANDSLIDE:
        return zona.hydrogeological
    if hazard is HazardType.FLOOD:
        return max(zona.hydraulic, zona.hydrogeological)
    return None


def _uno(avvisi: Iterable[bool | None]) -> bool | None:
    """Vero se almeno uno avvisa, falso solo se si sa che nessuno avvisa."""
    visti = list(avvisi)
    if any(visti):
        return True
    return None if not visti or None in visti else False


def _caso(limen: bool | None, bollettino: bool | None) -> str:
    if limen is None or bollettino is None:
        return "non confrontabile"
    return {
        (True, True): "entrambi",
        (True, False): "solo Limen",
        (False, True): "solo bollettino",
        (False, False): "nessuno",
    }[limen, bollettino]


def confronta(
    hazard: HazardType,
    quando: datetime,
    previsioni: Sequence[PrevisioneComune],
    bollettino: Bulletin | None,
) -> dict[str, Any]:
    giorno = giorno_italiano(quando)
    inizio = datetime.combine(giorno, time(), tzinfo=ROMA)

    limen: list[dict[str, Any]] = []
    for p in previsioni:
        valida = p.calcolata is not None and p.calcolata < inizio
        limen.append(
            {
                "istat": p.istat,
                "nome": p.nome,
                "stato": "assente"
                if p.calcolata is None
                else "valida"
                if valida
                else "scritta a giorno iniziato",
                "avviso": p.avviso if valida else None,
                # In `comune_alerts` lo 0 di una previsione vuol dire «sotto
                # Moderato», non un punteggio calcolato: non si scrive come numero.
                "valore": (p.valore or None) if valida else None,
                "soglia": p.soglia if valida else None,
                "versione_parametri": p.versione if valida else None,
                "calcolata": p.calcolata.isoformat() if valida and p.calcolata else None,
            }
        )
    avviso_limen = _uno(r["avviso"] for r in limen)

    if hazard is HazardType.WILDFIRE:
        ufficiale: dict[str, Any] = {"stato": "non coperto", "avviso": None}
    elif bollettino is None or bollettino.issued >= inizio:
        ufficiale = {"stato": "non disponibile", "avviso": None}
    else:
        zone: list[dict[str, Any]] = []
        for p in previsioni:
            z = (
                bollettino.zone_at(p.lon, p.lat, giorno)
                if p.lon is not None and p.lat is not None
                else None
            )
            grado = livello(hazard, z) if z else None
            zone.append(
                {
                    "istat": p.istat,
                    "zona": z.name if z else None,
                    "livello": grado,
                    "avviso": None if grado is None else grado > 0,
                    "idrogeologico": z.hydrogeological if z else None,
                    "idraulico": z.hydraulic if z else None,
                    "temporali": z.thunderstorms if z else None,
                }
            )
        ufficiale = {
            "stato": "disponibile",
            "bollettino": bollettino.name,
            "emesso": bollettino.issued.isoformat(),
            "avviso": _uno(r["avviso"] for r in zone),
            "zone": zone,
        }

    return {
        "evento": {
            "pericolo": hazard.value,
            "quando": quando.isoformat(),
            "giorno": giorno.isoformat(),
        },
        "limen": {"avviso": avviso_limen, "comuni": limen},
        "bollettino": ufficiale,
        "caso": _caso(avviso_limen, ufficiale["avviso"]),
    }
