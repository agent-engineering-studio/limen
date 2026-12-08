"""Il catalogo degli eventi veri (#825): fonti unite, doppioni tolti, episodi, periodi.

Tutto qui è puro: le segnalazioni arrivano già con il comune ISTAT e la
regione presi dalla geometria (``catalogo_verita_repo``), e il catalogo che
ne esce è una funzione di quelle righe e di ``config/catalogo_verita.yaml``.
Due esecuzioni sulle stesse righe danno lo stesso catalogo, e la sua impronta
(:func:`impronta`) lo dice senza confrontarlo riga per riga.

Le unità sono quelle dell'epica #345: l'**evento** è un pericolo in un comune
in un momento (comune-evento); l'**episodio** è la perturbazione che ne fa
tanti insieme, ed è l'unità degli intervalli di confidenza.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.models.hazard import HazardType

Periodo = Literal["calibrazione", "prova", "esercizio", "escluso"]
_ORDINE_PERIODI: tuple[Periodo, ...] = ("calibrazione", "prova", "esercizio")


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fonte(_Rigido):
    pericolo: HazardType | None
    descrizione: str
    licenza: str
    raccolta: str
    indipendente_da_limen: bool
    #: Che cosa del motore è stato stimato su questa fonte: su quegli anni la
    #: misura non è fuori campione. Vuoto = nessuna taratura.
    usata_per_tarare: str | None = None


class Configurazione(_Rigido):
    doppione_ore: float = Field(gt=0)
    episodio_ore: float = Field(gt=0)
    episodi_obiettivo: int = Field(gt=0)
    precisione_ora: list[str]
    precisione_luogo: list[str]
    periodi: dict[HazardType, dict[Periodo, tuple[date, date]]]
    fonti: dict[str, Fonte]
    #: Di quanto l'AI del lab può spostare la data di un evento (#884). Fuori
    #: dall'impronta: è una regola di chi corregge, non un pezzo del catalogo.
    ai_max_shift_hours: float = Field(default=72, gt=0, exclude=True)

    @model_validator(mode="after")
    def _periodi_in_ordine_e_separati(self) -> Self:
        for hazard, periodi in self.periodi.items():
            if set(periodi) != set(_ORDINE_PERIODI):
                raise ValueError(f"{hazard}: servono {', '.join(_ORDINE_PERIODI)}")
            fine_prima: date | None = None
            for nome in _ORDINE_PERIODI:
                inizio, fine = periodi[nome]
                if inizio > fine:
                    raise ValueError(f"{hazard} {nome}: inizio dopo la fine")
                if fine_prima is not None and inizio <= fine_prima:
                    raise ValueError(f"{hazard} {nome}: si sovrappone al periodo prima")
                fine_prima = fine
        return self


def leggi_configurazione(testo: str) -> Configurazione:
    return Configurazione.model_validate(yaml.safe_load(testo))


@cache
def configurazione() -> Configurazione:
    testo = resources.files("limen.config").joinpath("catalogo_verita.yaml").read_text("utf-8")
    return leggi_configurazione(testo)


@dataclass(frozen=True, slots=True)
class Segnalazione:
    """Una riga di una fonte, già collocata in un comune."""

    hazard: HazardType
    fonte: str
    chiave: str
    quando: datetime
    istat: str
    regione: str
    precisione_ora: str | None
    precisione_luogo: str | None
    #: Testate distinte che riportano la segnalazione (la cronaca ne ha più
    #: d'una), e se fra le sue fonti c'è un ente: servono solo alla qualità
    #: (#874, ``core/truth_quality``), non entrano nel catalogo né nell'impronta.
    outlets: int = 1
    authority: bool = False


@dataclass(frozen=True, slots=True)
class Evento:
    """Un pericolo in un comune in un momento, dopo aver tolto i doppioni."""

    hazard: HazardType
    quando: datetime
    istat: str
    regione: str
    precisione_ora: str | None
    precisione_luogo: str | None
    #: La segnalazione tenuta (la più precisa) e tutte quelle fuse in essa.
    fonte: str
    chiave: str
    fonti: tuple[str, ...]
    segnalazioni: int
    episodio: str = ""
    periodo: Periodo = "escluso"


def _rango(valore: str | None, ordine: Sequence[str]) -> int:
    return ordine.index(valore) if valore in ordine else len(ordine)


def deduplica(righe: Iterable[Segnalazione], cfg: Configurazione) -> list[Evento]:
    """Stesso pericolo, stesso comune, entro ``doppione_ore`` dalla prima: un evento.

    Si tiene la segnalazione più precisa (ora, poi luogo, poi la prima in
    ordine di fonte e chiave, perché il risultato non dipenda dall'ordine di
    arrivo) e si ricordano le fonti fuse: un evento visto da due cataloghi è
    una conferma, non due eventi.
    """
    eventi = [fondi(g, cfg) for g in gruppi_doppioni(righe, cfg)]
    eventi.sort(key=lambda e: (e.hazard.value, e.quando, e.istat))
    return eventi


def gruppi_doppioni(righe: Iterable[Segnalazione], cfg: Configurazione) -> list[list[Segnalazione]]:
    """I gruppi di segnalazioni che :func:`deduplica` fonde, uno per evento.

    Servono a chi deve sapere *quali* segnalazioni stanno dietro un evento (la
    qualità delle evidenze satellitari, #830) senza rifare la regola.
    """
    finestra = timedelta(hours=cfg.doppione_ore)
    per_comune: dict[tuple[HazardType, str], list[Segnalazione]] = defaultdict(list)
    for r in righe:
        per_comune[(r.hazard, r.istat)].append(r)
    out: list[list[Segnalazione]] = []
    for gruppo in per_comune.values():
        gruppo.sort(key=lambda r: (r.quando, r.fonte, r.chiave))
        corrente: list[Segnalazione] = []
        for r in gruppo:
            if corrente and r.quando - corrente[0].quando > finestra:
                out.append(corrente)
                corrente = []
            corrente.append(r)
        if corrente:
            out.append(corrente)
    return out


def fondi(gruppo: list[Segnalazione], cfg: Configurazione) -> Evento:
    migliore = min(
        gruppo,
        key=lambda r: (
            _rango(r.precisione_ora, cfg.precisione_ora),
            _rango(r.precisione_luogo, cfg.precisione_luogo),
            r.fonte,
            r.chiave,
        ),
    )
    return Evento(
        hazard=migliore.hazard,
        quando=migliore.quando,
        istat=migliore.istat,
        regione=migliore.regione,
        precisione_ora=migliore.precisione_ora,
        precisione_luogo=migliore.precisione_luogo,
        fonte=migliore.fonte,
        chiave=migliore.chiave,
        fonti=tuple(sorted({r.fonte for r in gruppo})),
        segnalazioni=len(gruppo),
    )


def periodo_di(hazard: HazardType, inizio: date, fine: date, cfg: Configurazione) -> Periodo:
    """Il periodo che contiene tutto l'episodio; a cavallo o nel vuoto, ``escluso``."""
    for nome in _ORDINE_PERIODI:
        da, a = cfg.periodi[hazard][nome]
        if da <= inizio and fine <= a:
            return nome
    return "escluso"


def episodi(eventi: Iterable[Evento], cfg: Configurazione) -> list[Evento]:
    """Raggruppa per pericolo e regione: meno di ``episodio_ore`` fra due eventi, stesso episodio.

    Ogni evento prende l'identificativo dell'episodio e il periodo dell'intero
    episodio: un episodio non si spezza fra calibrazione e prova.
    """
    soglia = timedelta(hours=cfg.episodio_ore)
    per_regione: dict[tuple[HazardType, str], list[Evento]] = defaultdict(list)
    for e in eventi:
        per_regione[(e.hazard, e.regione)].append(e)
    out: list[Evento] = []
    ordinate = sorted(per_regione.items(), key=lambda kv: (kv[0][0].value, kv[0][1]))
    for (hazard, regione), gruppo in ordinate:
        gruppo.sort(key=lambda e: (e.quando, e.istat))
        blocchi: list[list[Evento]] = []
        for e in gruppo:
            if blocchi and e.quando - blocchi[-1][-1].quando <= soglia:
                blocchi[-1].append(e)
            else:
                blocchi.append([e])
        for blocco in blocchi:
            primo, ultimo = blocco[0].quando, blocco[-1].quando
            nome = f"{hazard.value}:{regione}:{primo:%Y-%m-%dT%H}"
            periodo = periodo_di(hazard, primo.date(), ultimo.date(), cfg)
            out.extend(replace(e, episodio=nome, periodo=periodo) for e in blocco)
    out.sort(key=lambda e: (e.hazard.value, e.quando, e.istat))
    return out


def stagione(quando: datetime) -> str:
    return ("inverno", "primavera", "estate", "autunno")[(quando.month % 12) // 3]


@dataclass(frozen=True, slots=True)
class Conteggi:
    """I numeri di un pericolo: quanti eventi ed episodi, dove, quando, da chi."""

    hazard: HazardType
    segnalazioni: int
    eventi: int
    doppioni_tolti: int
    confermati_da_piu_fonti: int
    episodi: dict[str, int]
    eventi_per_periodo: dict[str, int]
    per_regione: dict[str, int]
    per_stagione: dict[str, int]
    per_fonte: dict[str, int]
    per_anno: dict[int, int]
    #: Mezza ampiezza dell'intervallo di Wilson al 95 % su una quota colta del
    #: 90 %, con tanti episodi quanti ne ha la prova: quanto finemente si può
    #: dire «90 %» con questo campione.
    precisione_al_90_in_prova: float | None


def wilson_mezza_ampiezza(p: float, n: int, z: float = 1.96) -> float | None:
    """Pure: la mezza ampiezza dell'intervallo di Wilson, o ``None`` senza campione."""
    if n <= 0:
        return None
    denominatore = 1 + z * z / n
    return z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominatore


def conteggi(
    segnalazioni: Sequence[Segnalazione], eventi: Sequence[Evento], hazard: HazardType
) -> Conteggi:
    mie = [e for e in eventi if e.hazard is hazard]
    grezze = sum(1 for s in segnalazioni if s.hazard is hazard)
    episodi_per_periodo: dict[str, set[str]] = defaultdict(set)
    for e in mie:
        episodi_per_periodo[e.periodo].add(e.episodio)
    n_prova = len(episodi_per_periodo.get("prova", set()))
    return Conteggi(
        hazard=hazard,
        segnalazioni=grezze,
        eventi=len(mie),
        doppioni_tolti=grezze - len(mie),
        confermati_da_piu_fonti=sum(1 for e in mie if len(e.fonti) > 1),
        episodi={k: len(v) for k, v in sorted(episodi_per_periodo.items())},
        eventi_per_periodo=dict(sorted(Counter(e.periodo for e in mie).items())),
        per_regione=dict(Counter(e.regione for e in mie).most_common()),
        per_stagione=dict(sorted(Counter(stagione(e.quando) for e in mie).items())),
        per_fonte=dict(Counter(f for e in mie for f in e.fonti).most_common()),
        per_anno=dict(sorted(Counter(e.quando.year for e in mie).items())),
        precisione_al_90_in_prova=wilson_mezza_ampiezza(0.9, n_prova),
    )


def riga(e: Evento) -> dict[str, str | int | None]:
    """Una riga del catalogo, in testo: ciò che si scrive su disco e si impronta."""
    d = asdict(e)
    return {
        **d,
        "hazard": e.hazard.value,
        "quando": e.quando.isoformat(),
        "fonti": "|".join(e.fonti),
    }


def impronta(eventi: Sequence[Evento], cfg: Configurazione) -> str:
    """SHA-256 del catalogo e della configurazione, in JSON canonico."""
    corpo = json.dumps(
        {"configurazione": cfg.model_dump(mode="json"), "eventi": [riga(e) for e in eventi]},
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(corpo.encode("utf-8")).hexdigest()


__all__ = [
    "Configurazione",
    "Conteggi",
    "Evento",
    "Fonte",
    "Periodo",
    "Segnalazione",
    "configurazione",
    "conteggi",
    "deduplica",
    "episodi",
    "fondi",
    "gruppi_doppioni",
    "impronta",
    "leggi_configurazione",
    "periodo_di",
    "riga",
    "stagione",
    "wilson_mezza_ampiezza",
]
