"""Il registro degli esperimenti del laboratorio (#834, migrazione 107).

La coda la scrive `limen lab aggiungi`, la consuma il container `limen-lab`
una riga alla volta, la legge la pagina `#/laboratorio`. La decisione GO/NO-GO
la scrive solo `limen lab decidi`: nessun codice qui la deriva dalle metriche.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.data.db import acquire

STATI = ("in_coda", "in_corso", "finito", "fallito", "annullato")
DECISIONI = ("GO", "NO-GO")


@dataclass(frozen=True, slots=True)
class Esperimento:
    id: int
    nome: str
    descrizione: str
    hazard_type: str | None
    comando: str
    parametri: dict[str, str]
    argomenti: list[str]
    issue: int | None
    stato: str
    priorita: int
    creato_at: datetime
    iniziato_at: datetime | None
    finito_at: datetime | None
    avanzamento: dict[str, Any] | None
    metriche: dict[str, Any] | None
    provenienza: dict[str, Any] | None
    errore: str | None
    decisione: str | None
    decisione_nota: str | None
    decisione_at: datetime | None
    report: str | None = None


_COLONNE = """
    id, nome, descrizione, hazard_type::text AS hazard_type, comando, parametri,
    argomenti, issue, stato, priorita, creato_at, iniziato_at, finito_at, avanzamento, metriche,
    provenienza, errore, decisione, decisione_nota, decisione_at
"""


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _da_riga(r: Any, *, report: bool = False) -> Esperimento:
    return Esperimento(
        id=r["id"],
        nome=r["nome"],
        descrizione=r["descrizione"],
        hazard_type=r["hazard_type"],
        comando=r["comando"],
        parametri=_json(r["parametri"]) or {},
        argomenti=list(r["argomenti"]),
        issue=r["issue"],
        stato=r["stato"],
        priorita=r["priorita"],
        creato_at=r["creato_at"],
        iniziato_at=r["iniziato_at"],
        finito_at=r["finito_at"],
        avanzamento=_json(r["avanzamento"]),
        metriche=_json(r["metriche"]),
        provenienza=_json(r["provenienza"]),
        errore=r["errore"],
        decisione=r["decisione"],
        decisione_nota=r["decisione_nota"],
        decisione_at=r["decisione_at"],
        report=r["report"] if report else None,
    )


async def aggiungi(
    *,
    nome: str,
    hazard: str | None,
    comando: str,
    parametri: dict[str, str],
    argomenti: list[str] | None = None,
    issue: int | None = None,
    descrizione: str = "",
    priorita: int = 0,
    solo_se_nuovo: bool = False,
) -> int | None:
    """Mette in coda; con ``solo_se_nuovo`` non fa niente se il nome c'è già.

    Il programma lo chiama a ogni avvio del container: una misura già in coda,
    corsa o fallita non torna in coda da sola. Rimetterla è una scelta.
    """
    async with acquire() as conn:
        nuovo: int | None = await conn.fetchval(
            """
            INSERT INTO esperimenti
                (nome, descrizione, hazard_type, comando, parametri, argomenti, issue, priorita)
            SELECT $1, $2, $3::hazard_type, $4, $5::jsonb, $6, $7, $8
            WHERE NOT $9 OR NOT EXISTS (SELECT 1 FROM esperimenti WHERE nome = $1)
            RETURNING id
            """,
            nome,
            descrizione,
            hazard,
            comando,
            json.dumps(parametri),
            argomenti or [],
            issue,
            priorita,
            solo_se_nuovo,
        )
    return nuovo


async def lista(limite: int = 200) -> list[Esperimento]:
    """Prima quelli in corso, poi la coda nell'ordine in cui partirà, poi i finiti."""
    async with acquire() as conn:
        righe = await conn.fetch(
            f"""
            SELECT {_COLONNE} FROM esperimenti
            ORDER BY CASE stato WHEN 'in_corso' THEN 0 WHEN 'in_coda' THEN 1 ELSE 2 END,
                     CASE WHEN stato = 'in_coda' THEN -priorita END,
                     CASE WHEN stato = 'in_coda' THEN creato_at END,
                     coalesce(finito_at, creato_at) DESC, id DESC
            LIMIT $1
            """,
            limite,
        )
    return [_da_riga(r) for r in righe]


async def dettaglio(esperimento_id: int) -> Esperimento | None:
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"SELECT {_COLONNE}, report FROM esperimenti WHERE id = $1", esperimento_id
        )
    return _da_riga(r, report=True) if r is not None else None


async def prendi_prossimo() -> Esperimento | None:
    """Il prossimo della coda, già segnato ``in_corso``: due runner non lo prendono insieme."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"""
            UPDATE esperimenti SET stato = 'in_corso', iniziato_at = now(), avanzamento = NULL
            WHERE id = (
                SELECT id FROM esperimenti WHERE stato = 'in_coda'
                ORDER BY priorita DESC, creato_at, id
                LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            RETURNING {_COLONNE}
            """
        )
    return _da_riga(r) if r is not None else None


async def avanza(esperimento_id: int, avanzamento: dict[str, Any]) -> None:
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET avanzamento = $2::jsonb WHERE id = $1 AND stato = 'in_corso'",
            esperimento_id,
            json.dumps(avanzamento),
        )


async def chiudi(
    esperimento_id: int,
    *,
    stato: str,
    metriche: dict[str, Any] | None = None,
    report: str | None = None,
    provenienza: dict[str, Any] | None = None,
    errore: str | None = None,
) -> None:
    async with acquire() as conn:
        await conn.execute(
            """
            UPDATE esperimenti
            SET stato = $2, finito_at = now(), metriche = $3::jsonb, report = $4,
                provenienza = $5::jsonb, errore = $6
            WHERE id = $1 AND stato = 'in_corso'
            """,
            esperimento_id,
            stato,
            json.dumps(metriche) if metriche is not None else None,
            report,
            json.dumps(provenienza) if provenienza is not None else None,
            errore,
        )


async def interrotti() -> int:
    """Al riavvio del runner, ciò che era ``in_corso`` non finirà più: fallito, con la causa."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            """
            UPDATE esperimenti
            SET stato = 'fallito', finito_at = now(),
                errore = 'interrotto: il laboratorio si è fermato durante la corsa'
            WHERE stato = 'in_corso'
            """
        )
    return int(esito.split()[-1])


async def annulla(esperimento_id: int) -> bool:
    """Solo dalla coda: una corsa partita si ferma fermando il container."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            "UPDATE esperimenti SET stato = 'annullato', finito_at = now() "
            "WHERE id = $1 AND stato = 'in_coda'",
            esperimento_id,
        )
    return esito.endswith(" 1")


async def decidi(esperimento_id: int, decisione: str, nota: str) -> bool:
    """La decisione umana, solo su un esperimento finito."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            """
            UPDATE esperimenti
            SET decisione = $2, decisione_nota = $3, decisione_at = now()
            WHERE id = $1 AND stato = 'finito'
            """,
            esperimento_id,
            decisione,
            nota,
        )
    return esito.endswith(" 1")


__all__ = [
    "DECISIONI",
    "STATI",
    "Esperimento",
    "aggiungi",
    "annulla",
    "avanza",
    "chiudi",
    "decidi",
    "dettaglio",
    "interrotti",
    "lista",
    "prendi_prossimo",
]
