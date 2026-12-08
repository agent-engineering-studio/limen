"""Le proposte del planner del laboratorio (#870, migrazione 113).

Una proposta è registrata dal broker già validata (``proposta``) o con i
motivi del rifiuto (``rifiutata``). Diventa una corsa solo con
:func:`accetta`, che in una transazione mette la riga in ``esperimenti`` e
chiude la proposta: una proposta accettata due volte non fa due corse.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from limen.core.command_names import canonical_command
from limen.core.lab_broker import BrokeredRun
from limen.data.db import acquire
from limen.data.repos import esperimenti_repo


@dataclass(frozen=True, slots=True)
class Proposta:
    id: int
    hazard: str
    comando: str
    parametri: dict[str, str]
    identita: str
    nome: str
    ipotesi: dict[str, Any]
    prove: tuple[str, ...]
    spazio_sha256: str
    modello: str | None
    stato: str
    motivi: list[str]
    esperimento_id: int | None
    deciso_da: str | None
    deciso_at: datetime | None
    creata_at: datetime


_COLONNE = (
    "id, hazard_type::text AS hazard, comando, parametri, identita, nome, ipotesi, prove,"
    " spazio_sha256, modello, stato, motivi, esperimento_id, deciso_da, deciso_at, creata_at"
)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _riga(r: Any) -> Proposta:
    return Proposta(
        id=r["id"],
        hazard=r["hazard"],
        comando=canonical_command(r["comando"]),
        parametri=_json(r["parametri"]),
        identita=r["identita"],
        nome=r["nome"],
        ipotesi=_json(r["ipotesi"]),
        prove=tuple(r["prove"]),
        spazio_sha256=r["spazio_sha256"],
        modello=r["modello"],
        stato=r["stato"],
        motivi=list(_json(r["motivi"])),
        esperimento_id=r["esperimento_id"],
        deciso_da=r["deciso_da"],
        deciso_at=r["deciso_at"],
        creata_at=r["creata_at"],
    )


async def gia_nota(identita: str) -> str | None:
    """Perché la stessa misura non serve di nuovo; ``None`` se è nuova."""
    async with acquire() as conn:
        eid = await conn.fetchval(
            "SELECT id FROM esperimenti WHERE identita = $1 ORDER BY id LIMIT 1", identita
        )
        if eid is not None:
            return f"la stessa misura è già l'esperimento {eid}"
        r = await conn.fetchrow(
            "SELECT id, stato FROM lab_proposte WHERE identita = $1"
            " AND (stato = 'proposta' OR (stato = 'rifiutata' AND deciso_da <> 'broker'))"
            " ORDER BY id DESC LIMIT 1",
            identita,
        )
    if r is None:
        return None
    if r["stato"] == "rifiutata":
        # Un rifiuto dell'operatore vale anche per il giro dopo del planner.
        return f"la stessa misura è stata rifiutata (proposta {r['id']})"
    return f"la stessa misura è già la proposta {r['id']}"


async def oggi(*, baseline: bool = False) -> tuple[int, int]:
    """(proposte registrate, proposte messe in coda in automatico) nel giorno UTC di oggi.

    In coda in automatico: dal planner (``LAB__PLANNER_ENQUEUE``) o dal
    decisore AI. Il tetto ``max_enqueued_per_day`` è uno solo per tutti e due;
    l'operatore non ha tetti. Il modello e la baseline senza AI hanno tetti
    separati: il confronto non deve far mancare spazio all'uno per colpa dell'altra."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            """
            SELECT count(*) FILTER (WHERE creata_at >= date_trunc('day', now() AT TIME ZONE 'UTC')
                                                       AT TIME ZONE 'UTC') AS registrate,
                   count(*) FILTER (WHERE stato = 'accettata'
                                    AND (deciso_da = 'planner' OR deciso_da LIKE 'ai-decider:%')
                                    AND deciso_at >= date_trunc('day', now() AT TIME ZONE 'UTC')
                                                     AT TIME ZONE 'UTC') AS accettate
            FROM lab_proposte
            WHERE (coalesce(modello, '') = 'baseline') = $1
            """,
            baseline,
        )
    return int(r["registrate"]), int(r["accettate"])


async def registra(
    run: BrokeredRun,
    *,
    ipotesi: dict[str, Any],
    prove: Sequence[str],
    spazio_sha256: str,
    modello: str | None,
) -> Proposta | None:
    """Una proposta valida; ``None`` se la stessa misura aspetta già (indice unico)."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"""
            INSERT INTO lab_proposte
                (hazard_type, comando, parametri, identita, nome, ipotesi, prove,
                 spazio_sha256, modello)
            VALUES ($1::hazard_type, $2, $3::jsonb, $4, $5, $6::jsonb, $7, $8, $9)
            ON CONFLICT (identita) WHERE stato = 'proposta' DO NOTHING
            RETURNING {_COLONNE}
            """,
            run.hazard,
            run.comando,
            json.dumps(run.parametri),
            run.identita,
            run.nome,
            json.dumps(ipotesi),
            list(prove),
            spazio_sha256,
            modello,
        )
    return None if r is None else _riga(r)


async def registra_rifiuto(
    hazard: str,
    richiesta: dict[str, Any],
    motivi: Sequence[str],
    *,
    ipotesi: dict[str, Any],
    prove: Sequence[str],
    spazio_sha256: str,
    modello: str | None,
) -> int:
    """Una richiesta che il broker ha rifiutato: resta, con i motivi, per il confronto."""
    async with acquire() as conn, conn.transaction():
        pid: int = await conn.fetchval(
            """
            INSERT INTO lab_proposte
                (hazard_type, comando, parametri, identita, nome, ipotesi, prove,
                 spazio_sha256, modello, motivi)
            VALUES ($1::hazard_type, $2, $3::jsonb, 'rifiutata:' || gen_random_uuid()::text, $4,
                    $5::jsonb, $6, $7, $8, $9::jsonb)
            RETURNING id
            """,
            hazard,
            str(richiesta.get("kind", "")),
            json.dumps(richiesta, default=str),
            f"rifiutata · {ipotesi.get('id', '?')}",
            json.dumps(ipotesi),
            list(prove),
            spazio_sha256,
            modello,
            json.dumps(list(motivi)),
        )
        await conn.execute(
            "UPDATE lab_proposte SET stato = 'rifiutata', deciso_da = 'broker', deciso_at = now()"
            " WHERE id = $1",
            pid,
        )
    return pid


async def accetta(proposta_id: int, *, da: str, priorita: int) -> int | None:
    """La proposta diventa una corsa in coda; ritorna l'esperimento, o ``None``.

    ``None`` se non è (più) una proposta aperta, o se nel frattempo la stessa
    misura è entrata in coda per altra via: allora la proposta si chiude
    rifiutata con il motivo."""
    async with acquire() as conn, conn.transaction():
        # Lo stesso lock di `esperimenti_repo.accoda_se_nuove`: il programma e
        # un'accettazione sulla stessa misura non fanno due righe.
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('limen-lab-programma'))")
        r = await conn.fetchrow(
            f"SELECT {_COLONNE} FROM lab_proposte WHERE id = $1 AND stato = 'proposta' FOR UPDATE",
            proposta_id,
        )
        if r is None:
            return None
        p = _riga(r)
        doppio = await conn.fetchval(
            "SELECT id FROM esperimenti WHERE identita = $1 LIMIT 1", p.identita
        )
        if doppio is not None:
            await conn.execute(
                "UPDATE lab_proposte SET stato = 'rifiutata', motivi = $2::jsonb,"
                " deciso_da = $3, deciso_at = now() WHERE id = $1",
                p.id,
                json.dumps([f"la stessa misura è già l'esperimento {doppio}"]),
                da,
            )
            return None
        ipotesi = p.ipotesi
        eid = await esperimenti_repo.inserisci(
            conn,
            esperimenti_repo.Nuova(
                nome=p.nome,
                hazard=p.hazard,
                comando=p.comando,
                parametri=p.parametri,
                descrizione=(
                    f"Proposta {p.id} del planner. Ipotesi: {ipotesi.get('statement', '')} "
                    f"Falsificata se: {ipotesi.get('falsified_if', '')} "
                    f"Prove: {', '.join(p.prove)}."
                ),
                priorita=priorita,
            ),
        )
        await conn.execute(
            "UPDATE lab_proposte SET stato = 'accettata', esperimento_id = $2, deciso_da = $3,"
            " deciso_at = now() WHERE id = $1",
            p.id,
            eid,
            da,
        )
    return eid


async def rifiuta(proposta_id: int, *, da: str, motivo: str) -> bool:
    async with acquire() as conn:
        esito: str = await conn.execute(
            "UPDATE lab_proposte SET stato = 'rifiutata', motivi = motivi || $2::jsonb,"
            " deciso_da = $3, deciso_at = now() WHERE id = $1 AND stato = 'proposta'",
            proposta_id,
            json.dumps([motivo]),
            da,
        )
    return esito.endswith(" 1")


async def lista(limite: int = 100) -> list[Proposta]:
    async with acquire() as conn:
        righe = await conn.fetch(
            f"SELECT {_COLONNE} FROM lab_proposte ORDER BY id DESC LIMIT $1", limite
        )
    return [_riga(r) for r in righe]


async def dal(start: datetime) -> list[Proposta]:
    """Le proposte create o decise da ``start``, dalla più recente (#879)."""
    async with acquire() as conn:
        righe = await conn.fetch(
            f"SELECT {_COLONNE} FROM lab_proposte"
            " WHERE creata_at >= $1 OR deciso_at >= $1 ORDER BY id DESC",
            start,
        )
    return [_riga(r) for r in righe]


async def conta() -> int:
    """Le proposte registrate, di ogni stato e proponente."""
    async with acquire() as conn:
        n: int = await conn.fetchval("SELECT count(*) FROM lab_proposte")
    return n


__all__ = [
    "Proposta",
    "accetta",
    "conta",
    "dal",
    "gia_nota",
    "lista",
    "oggi",
    "registra",
    "registra_rifiuto",
    "rifiuta",
]
