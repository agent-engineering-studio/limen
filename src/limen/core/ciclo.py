"""I dati sono pronti da pubblicare? La regola di ``limen cycle``, senza database.

Un dato che manca non è mai «pronto»: una regione senza una corsa riuscita
finisce nell'elenco delle vecchie, con il suo nome.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from functools import cache
from importlib import resources
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field


class LimitiCiclo(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    eta_massima_punteggi_minuti: int = Field(ge=1)
    eta_massima_previsione_ore: int = Field(ge=1)
    quota_minima_misurata: float = Field(gt=0, le=1)
    battito_massimo_secondi: int = Field(ge=1)
    attesa_battito_secondi: int = Field(ge=1)
    attesa_comuni_secondi: int = Field(ge=1)


@cache
def carica_limiti() -> LimitiCiclo:
    testo = resources.files("limen.config").joinpath("ciclo.yaml").read_text("utf-8")
    return LimitiCiclo.model_validate(yaml.safe_load(testo))


@dataclass(frozen=True, slots=True)
class CorsaPrevisione:
    """L'ultima previsione riuscita di un pericolo: quando, e quali regioni per scadenza."""

    finita: datetime
    regioni: Mapping[int, frozenset[str]]


@dataclass(frozen=True, slots=True)
class StatoCiclo:
    worker_vivo: bool
    #: Coppie (regione, pericolo) senza una valutazione recente.
    punteggi_vecchi: tuple[tuple[str, str], ...]
    #: Coppie (regione, pericolo) valutate ma con troppe celle non misurate; si
    #: guardano solo quando non c'è più niente di vecchio.
    non_misurati: tuple[tuple[str, str], ...]
    #: Coppie (regione, pericolo) con i comuni ancora al giro prima delle celle.
    comuni_indietro: tuple[tuple[str, str], ...]
    #: Pericoli senza l'allerta di oggi per comune ricalcolata di recente.
    allerte_vecchie: tuple[str, ...]
    #: Pericoli senza una previsione recente e completa, allerte per comune comprese.
    previsioni_vecchie: tuple[str, ...]
    #: Giorni dall'ultimo stato FWI; ``None`` se la catena è vuota o non serve.
    fwi_fermo_giorni: int | None

    @property
    def pronto(self) -> bool:
        return self.punteggi_pronti and not self.previsioni_vecchie

    @property
    def punteggi_pronti(self) -> bool:
        return not (
            self.punteggi_vecchi
            or self.non_misurati
            or self.comuni_indietro
            or self.allerte_vecchie
        )

    def come_json(self) -> dict[str, Any]:
        return {"pronto": self.pronto, **asdict(self)}


def punteggi_vecchi(
    regioni: Sequence[str],
    pericoli: Sequence[str],
    valutate: Mapping[tuple[str, str], datetime],
    adesso: datetime,
    limiti: LimitiCiclo,
) -> tuple[tuple[str, str], ...]:
    minimo = adesso - timedelta(minutes=limiti.eta_massima_punteggi_minuti)
    return tuple(
        (aoi, pericolo)
        for pericolo in pericoli
        for aoi in regioni
        if (quando := valutate.get((aoi, pericolo))) is None or quando < minimo
    )


def valuta(
    *,
    regioni: Sequence[str],
    pericoli: Sequence[str],
    scadenze: Iterable[int],
    valutate: Mapping[tuple[str, str], datetime],
    quote: Mapping[tuple[str, str], float] | None,
    comuni_indietro: Iterable[tuple[str, str]],
    allerte: Mapping[tuple[str, int], datetime],
    previsioni: Mapping[str, CorsaPrevisione],
    battito: datetime | None,
    fwi_ultimo: date | None,
    adesso: datetime,
    limiti: LimitiCiclo,
) -> StatoCiclo:
    if not regioni or not pericoli:
        raise ValueError("nessuna regione o nessun pericolo da valutare")
    vecchi = punteggi_vecchi(regioni, pericoli, valutate, adesso, limiti)
    if quote is None and not vecchi:
        raise ValueError("punteggi freschi senza la quota di celle misurate")
    minimo = adesso - timedelta(minutes=limiti.eta_massima_punteggi_minuti)
    minimo_previsione = adesso - timedelta(hours=limiti.eta_massima_previsione_ore)
    attese = frozenset(regioni)
    ore = tuple(scadenze)

    def allertata(pericolo: str, orizzonte: int, dal: datetime) -> bool:
        quando = allerte.get((pericolo, orizzonte))
        return quando is not None and quando >= dal

    def prevista(pericolo: str) -> bool:
        corsa = previsioni.get(pericolo)
        return (
            corsa is not None
            and corsa.finita >= minimo_previsione
            and all(attese <= corsa.regioni.get(h, frozenset()) for h in ore)
            and all(allertata(pericolo, h, minimo_previsione) for h in ore)
        )

    return StatoCiclo(
        worker_vivo=battito is not None
        and adesso - battito <= timedelta(seconds=limiti.battito_massimo_secondi),
        punteggi_vecchi=vecchi,
        non_misurati=tuple(
            (aoi, pericolo)
            for pericolo in pericoli
            for aoi in regioni
            if quote is not None and quote.get((aoi, pericolo), 0.0) < limiti.quota_minima_misurata
        ),
        comuni_indietro=tuple(c for c in comuni_indietro if c[0] in attese and c[1] in pericoli),
        allerte_vecchie=tuple(p for p in pericoli if not allertata(p, 0, minimo)),
        previsioni_vecchie=tuple(p for p in pericoli if not prevista(p)),
        fwi_fermo_giorni=None if fwi_ultimo is None else (adesso.date() - fwi_ultimo).days,
    )
