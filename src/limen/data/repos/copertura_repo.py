"""Quanta parte dell'Italia ha ciascun dato del catalogo (#404).

Celle di ``cell_static_factors`` con un valore nella colonna della voce,
**regione per regione** (la prontezza di un pericolo chiede che il dato ci
sia in ogni regione seminata), o righe della tabella della voce. Una sola
scansione della tabella delle celle per tutte le colonne: l'endpoint che la
usa è pubblico. I nomi di colonna e tabella vengono dal catalogo del
pacchetto, validati come identificatori al caricamento, non da un input.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from limen.config.catalogo_dati import CatalogoDati, VoceDato
from limen.data.db import acquire


@dataclass(frozen=True, slots=True)
class Copertura:
    celle_totali: int
    regioni: int
    #: Per id di voce: celle con il dato, o righe della tabella.
    totali: dict[str, int]
    #: Per regione e id di voce (solo le voci misurate per cella).
    per_regione: dict[str, dict[str, int]]
    #: Le celle di ogni regione seminata.
    celle_per_regione: dict[str, int]
    #: Per regione e id di voce, le celle con un valore > 0 (solo le voci con
    #: ``informativo``): una colonna scritta a zero ovunque non è un dato.
    informativi_per_regione: dict[str, dict[str, int]] = field(default_factory=dict)


async def leggi(catalogo: CatalogoDati) -> Copertura:
    colonne = {v.id: v.misura.colonna for v in catalogo.voci if v.misura.colonna is not None}
    veri = {v.id for v in catalogo.voci if v.misura.conta == "veri"}
    conte = ", ".join(
        f"count(*) FILTER (WHERE f.{col}) AS {id_}" if id_ in veri else f"count(f.{col}) AS {id_}"
        for id_, col in colonne.items()
    )
    positivi = {
        v.id: v.misura.colonna
        for v in catalogo.voci
        if v.misura.colonna is not None and v.misura.informativo == "positivi"
    }
    conte += "".join(
        f", count(*) FILTER (WHERE f.{col} > 0) AS i_{id_}" for id_, col in positivi.items()
    )
    async with acquire() as conn:
        righe = await conn.fetch(
            f"SELECT g.aoi_id, count(*) AS celle, {conte} "
            # Dalla griglia: una regione seminata ma senza fattori non ha righe in
            # `cell_static_factors`, e partendo da lì non esisterebbe, così il
            # pericolo risulterebbe «pronto» con due regioni caricate su venti.
            "FROM grid_cells g LEFT JOIN cell_static_factors f ON f.cell_id = g.id "
            "GROUP BY g.aoi_id"
        )
        regioni = int(await conn.fetchval("SELECT count(*) FROM aoi") or 0)
        totali: dict[str, int] = {}
        for voce in catalogo.voci:
            if voce.misura.tabella is not None:
                totali[voce.id] = int(
                    await conn.fetchval(f"SELECT count(*) FROM {voce.misura.tabella}") or 0
                )
    per_regione = {str(r["aoi_id"]): {id_: int(r[id_]) for id_ in colonne} for r in righe}
    for id_ in colonne:
        totali[id_] = sum(conte_[id_] for conte_ in per_regione.values())
    return Copertura(
        celle_totali=sum(int(r["celle"]) for r in righe),
        regioni=regioni,
        totali=totali,
        per_regione=per_regione,
        celle_per_regione={str(r["aoi_id"]): int(r["celle"]) for r in righe},
        informativi_per_regione={
            str(r["aoi_id"]): {id_: int(r[f"i_{id_}"]) for id_ in positivi} for r in righe
        },
    )


@dataclass(frozen=True, slots=True)
class StepLoad:
    """L'ultimo giro di un passo del bootstrap statico in una regione."""

    version: str
    loaded_at: datetime


@dataclass(frozen=True, slots=True)
class ComuneCoverage:
    istat_code: str
    name: str
    aoi_id: str
    cells: int
    #: Per id di voce: le celle del comune con un valore nella colonna.
    with_value: dict[str, int]
    #: Per passo del bootstrap: l'ultimo giro registrato nella regione del comune.
    steps: dict[str, StepLoad]


def comune_layers(catalogo: CatalogoDati) -> tuple[VoceDato, ...]:
    """Le voci contate per cella sui valori: le sole di cui una quota del
    comune dice «quanto è coperto». Una colonna booleana col default ``false``
    (``conta: veri``) non distingue «calcolato, no» da «mai calcolato»."""
    return tuple(
        v for v in catalogo.voci if v.misura.colonna is not None and v.misura.conta == "valori"
    )


async def comune_coverage(catalogo: CatalogoDati, istat_code: str) -> ComuneCoverage | None:
    """Le celle del comune con ciascun dato, e l'ultimo caricamento per regione.

    Le celle vengono da ``cell_comune_tutte`` filtrata sul codice: l'indice
    ``cell_comune_istat_idx`` e la chiave di ``cell_comune_extra`` danno le
    poche centinaia di celle del comune, poi una lettura per chiave in
    ``cell_static_factors`` per ognuna — mai la scansione delle 312.000 celle.
    ``None`` se il comune non esiste.
    """
    voci = comune_layers(catalogo)
    conte = "".join(f", count(f.{v.misura.colonna}) AS {v.id}" for v in voci)
    steps = sorted({v.bootstrap_step for v in voci if v.bootstrap_step})
    async with acquire() as conn:
        riga = await conn.fetchrow(
            f"SELECT c.name, c.aoi_id, count(t.cell_id) AS cells{conte} "
            "FROM comuni c "
            # Il filtro sul codice scritto nel join e non derivato da `c`: così
            # arriva dentro i due rami della vista anche dal lato nullable.
            "LEFT JOIN cell_comune_tutte t ON t.istat_code = $1 "
            "LEFT JOIN cell_static_factors f ON f.cell_id = t.cell_id "
            "WHERE c.istat_code = $1 GROUP BY c.name, c.aoi_id",
            istat_code,
        )
        if riga is None:
            return None
        aoi_id = str(riga["aoi_id"])
        giri = await conn.fetch(
            "SELECT DISTINCT ON (dataset) dataset, version, fetched_at "
            "FROM dataset_versions WHERE source = 'static_bootstrap' AND dataset = ANY($1::text[]) "
            "ORDER BY dataset, fetched_at DESC, id DESC",
            [f"{s}:{aoi_id}" for s in steps],
        )
    return ComuneCoverage(
        istat_code=istat_code,
        name=str(riga["name"]),
        aoi_id=aoi_id,
        cells=int(riga["cells"]),
        with_value={v.id: int(riga[v.id]) for v in voci},
        steps={
            str(g["dataset"]).rsplit(":", 1)[0]: StepLoad(
                version=str(g["version"]), loaded_at=g["fetched_at"]
            )
            for g in giri
        },
    )


__all__ = [
    "ComuneCoverage",
    "Copertura",
    "StepLoad",
    "comune_coverage",
    "comune_layers",
    "leggi",
]
