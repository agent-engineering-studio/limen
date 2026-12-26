"""Perché Limen ha sbagliato, con una regola semplice (#1055), e che cosa farne (#1056).

Puro: niente rete, niente database, nessun modello. Le regole e il loro ordine sono
fissati nel piano del gruppo 3, prima di avere un caso; vale la prima soddisfatta. Un
dato che manca non diventa mai una causa: è «dato mancante» o «non si può dire». Il
seguito si scrive accanto al caso e non avvia niente.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from functools import cache
from importlib import resources

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core.confronto_bollettino import ROMA, giorno_italiano
from limen.core.models.hazard import HazardType
from limen.core.rapporto_bollettino import EventoConfrontato, ZonaGiorno


class Causa(StrEnum):
    DATO_MANCANTE = "dato mancante"
    LUOGO_O_GIORNO = "luogo o giorno sbagliato"
    METEO = "meteo previsto sbagliato"
    SOGLIA = "soglia o formula"
    NON_REGISTRATO = "evento non registrato"
    NON_SI_SA = "non si può dire"


SEGUITO: Mapping[Causa, str] = {
    Causa.DATO_MANCANTE: "segnalare la fonte del dato",
    Causa.LUOGO_O_GIORNO: "nuovo fact-check di luogo e giorno",
    Causa.METEO: "confronto fra modelli meteo",
    Causa.SOGLIA: "bozza di esperimento per il laboratorio",
    Causa.NON_REGISTRATO: "nuovo fact-check della zona",
    Causa.NON_SI_SA: "nessuno, finché non arrivano altri dati",
}


class Regole(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rapporto_pioggia: float = Field(gt=1.0)
    scarto_mm: float = Field(ge=0.0)
    pioggia_evento_mm: float = Field(gt=0.0)
    ritardo_corsa_ore: int = Field(ge=0)


@cache
def regole() -> Regole:
    testo = resources.files("limen.config").joinpath("cause_disaccordi.yaml").read_text("utf-8")
    return Regole.model_validate(yaml.safe_load(testo))


@dataclass(frozen=True, slots=True)
class Pioggia:
    """Millimetri nella stessa finestra; ``None`` = non si sa, mai «non è piovuto»."""

    prevista: float | None = None
    misurata: float | None = None


@dataclass(frozen=True, slots=True)
class Errore:
    hazard: HazardType
    #: ``evento mancato``, ``avviso senza evento`` o ``evento non confrontabile``.
    tipo: str
    giorno: date
    luogo: str
    slug: str
    causa: Causa
    pioggia: Pioggia = Pioggia()

    @property
    def seguito(self) -> str:
        return SEGUITO[self.causa]


def ore_del_giorno(giorno: date) -> list[datetime]:
    """La fine di ogni ora del giorno italiano, in UTC: 24, o 23 e 25 al cambio dell'ora."""
    inizio, fine = (
        datetime.combine(d, time(), tzinfo=ROMA).astimezone(UTC)
        for d in (giorno, giorno + timedelta(days=1))
    )
    return [
        inizio + timedelta(hours=h + 1) for h in range(int((fine - inizio) / timedelta(hours=1)))
    ]


def totale(serie: Mapping[datetime, float | None], giorno: date) -> float | None:
    """I millimetri del giorno; ``None`` se manca anche una sola ora."""
    ore = [serie.get(h) for h in ore_del_giorno(giorno)]
    valide = [mm for mm in ore if mm is not None]
    return sum(valide) if len(valide) == len(ore) else None


def corsa_disponibile(calcolata: datetime, r: Regole, *, ogni_ore: int) -> datetime:
    """L'ultima corsa meteo che la previsione scritta a ``calcolata`` poteva avere."""
    limite = calcolata.astimezone(UTC) - timedelta(hours=r.ritardo_corsa_ore)
    return limite.replace(
        hour=limite.hour - limite.hour % ogni_ore, minute=0, second=0, microsecond=0
    )


def del_piu_piovoso(comuni: Mapping[str, Pioggia]) -> Pioggia:
    """Prevista e misurata del comune con più pioggia misurata, a parità il primo codice.

    Un comune non misurato potrebbe essere quello: allora non si sa.
    """
    misurati = [(-p.misurata, istat) for istat, p in comuni.items() if p.misurata is not None]
    if not misurati or len(misurati) < len(comuni):
        return Pioggia()
    return comuni[min(misurati)[1]]


def _molto_di_piu(a: float, b: float, r: Regole) -> bool:
    return a >= r.rapporto_pioggia * b and a - b >= r.scarto_mm


def causa(
    hazard: HazardType, *, mancato: bool, altrove: bool | None, pioggia: Pioggia, r: Regole
) -> Causa:
    """La causa di un errore **misurato**: un evento mancato o un avviso senza evento.

    ``altrove``: l'avviso (o l'evento) c'era in un altro comune della zona, in una
    zona confinante, o nella stessa zona il giorno prima o dopo; ``None`` = non si può escludere.
    """
    if altrove:
        return Causa.LUOGO_O_GIORNO
    # Il pericolo di incendio non si spiega con i millimetri di un giorno.
    if altrove is None or hazard is HazardType.WILDFIRE or pioggia.misurata is None:
        return Causa.NON_SI_SA
    if not mancato and pioggia.misurata >= r.pioggia_evento_mm:
        return Causa.NON_REGISTRATO
    if pioggia.prevista is None:
        return Causa.NON_SI_SA
    piu, meno = (
        (pioggia.misurata, pioggia.prevista) if mancato else (pioggia.prevista, pioggia.misurata)
    )
    return Causa.METEO if _molto_di_piu(piu, meno, r) else Causa.SOGLIA


def _altrove(
    zone: Sequence[ZonaGiorno], comuni: Iterable[str], giorno: date, *, per_avviso: bool
) -> bool | None:
    """Se lì intorno, il giorno stesso, o lì, il giorno prima o dopo, c'era ciò che manca:
    un avviso (``per_avviso``) o un evento. ``zone``: di un pericolo solo.

    ``None`` se non si può escludere: una di quelle zone non è misurata, o un giorno
    accanto non è nel confronto.
    """
    cercati = set(comuni)
    oggi = [z for z in zone if z.giorno == giorno]
    # Con la zona stessa: per un evento mancato, l'avviso era in un altro suo comune.
    intorno = {v for z in oggi if cercati & z.istat for v in (z.indice, *z.vicine)}
    gruppi = [[z for z in oggi if z.indice in intorno]]
    for scarto in (-1, 1):
        altro = giorno + timedelta(days=scarto)
        gruppi.append([z for z in zone if z.giorno == altro and cercati & z.istat])
    stati = [z.limen if per_avviso else z.evento for g in gruppi for z in g]
    if any(stati):
        return True
    return None if None in stati or not all(gruppi[1:]) else False


def errori(
    eventi: Iterable[EventoConfrontato],
    zone: Iterable[ZonaGiorno],
    r: Regole,
    piogge: Mapping[tuple[HazardType, date, str | int], Pioggia] | None = None,
) -> list[Errore]:
    """Gli errori di Limen, ognuno con la sua causa.

    ``piogge``: per pericolo, giorno e slug dell'evento, o indice della zona nel
    suo bollettino. I giorni appena fuori dal periodo non si vedono: ai suoi estremi la
    causa è «luogo o giorno sbagliato» oppure «non si può dire».
    """
    piogge = piogge or {}
    per_hazard: dict[HazardType, list[ZonaGiorno]] = {h: [] for h in HazardType}
    for z in zone:
        per_hazard[z.hazard].append(z)
    out: list[Errore] = []
    for e in eventi:
        giorno = giorno_italiano(e.quando)
        if not e.confrontabile:
            out.append(
                Errore(
                    e.hazard,
                    "evento non confrontabile",
                    giorno,
                    e.luogo,
                    e.slug,
                    Causa.DATO_MANCANTE,
                )
            )
        elif not e.limen:
            comuni = [c["istat"] for c in e.esito["limen"]["comuni"]]
            mm = piogge.get((e.hazard, giorno, e.slug), Pioggia())
            perche = causa(
                e.hazard,
                mancato=True,
                altrove=_altrove(per_hazard[e.hazard], comuni, giorno, per_avviso=True),
                pioggia=mm,
                r=r,
            )
            out.append(Errore(e.hazard, "evento mancato", giorno, e.luogo, e.slug, perche, mm))
    for hazard, mie in per_hazard.items():
        for z in mie:
            if not z.limen or z.evento:
                continue
            mm = piogge.get((hazard, z.giorno, z.indice), Pioggia())
            perche = causa(
                hazard,
                mancato=False,
                altrove=_altrove(mie, z.istat, z.giorno, per_avviso=False),
                pioggia=mm,
                r=r,
            )
            out.append(Errore(hazard, "avviso senza evento", z.giorno, z.luogo, "", perche, mm))
    return out


__all__ = [
    "SEGUITO",
    "Causa",
    "Errore",
    "Pioggia",
    "Regole",
    "causa",
    "corsa_disponibile",
    "del_piu_piovoso",
    "errori",
    "ore_del_giorno",
    "regole",
    "totale",
]
