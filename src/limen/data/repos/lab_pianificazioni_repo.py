"""Le sessioni del planner del laboratorio (#870 parte 2, migrazione 114)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from limen.core.lab_planner import Session
from limen.data.db import acquire


async def registra(
    *,
    hazard: str,
    proponente: str,
    modello: str | None,
    esito: str,
    modo: str | None = None,
    tentativi: int = 0,
    errori: Sequence[str] = (),
    prove: int = 0,
    richieste: int = 0,
    registrate: Sequence[int] = (),
    in_coda: Sequence[int] = (),
    rifiutate: int = 0,
    doppioni: int = 0,
    oltre_il_tetto: int = 0,
) -> int:
    async with acquire() as conn:
        sid: int = await conn.fetchval(
            """
            INSERT INTO lab_pianificazioni
                (hazard_type, proponente, modello, esito, modo, tentativi, errori, prove,
                 richieste, registrate, in_coda, rifiutate, doppioni, oltre_il_tetto)
            VALUES ($1::hazard_type, $2, $3, $4, $5, $6, $7::jsonb, $8, $9, $10, $11, $12,
                    $13, $14)
            RETURNING id
            """,
            hazard,
            proponente,
            modello,
            esito,
            modo,
            tentativi,
            json.dumps([e[:500] for e in errori]),
            prove,
            richieste,
            list(registrate),
            list(in_coda),
            rifiutate,
            doppioni,
            oltre_il_tetto,
        )
    return sid


async def recenti_del_modello(limite: int = 20) -> list[Session]:
    """Le ultime sessioni del modello, di ogni pericolo: il fornitore è uno solo."""
    async with acquire() as conn:
        righe = await conn.fetch(
            "SELECT iniziata_at, esito FROM lab_pianificazioni WHERE proponente = 'modello'"
            " ORDER BY iniziata_at DESC LIMIT $1",
            limite,
        )
    return [Session(r["iniziata_at"], r["esito"]) for r in righe]


async def confronto(da: datetime | None = None) -> list[dict[str, Any]]:
    """Per proponente e pericolo: sessioni, richieste, proposte e cosa ne è stato.

    «Utile» è una corsa finita che l'operatore ha deciso GO: Limen non decide
    da solo che una misura è servita."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            WITH s AS (
                SELECT proponente, hazard_type::text AS hazard,
                       count(*) AS sessioni,
                       count(*) FILTER (WHERE esito = 'errore_chiamata') AS errori_chiamata,
                       count(*) FILTER (WHERE esito = 'fallback') AS fuori_contratto,
                       count(*) FILTER (WHERE esito = 'saltata') AS saltate,
                       coalesce(sum(richieste), 0) AS richieste,
                       coalesce(sum(rifiutate), 0) AS rifiutate_broker,
                       coalesce(sum(doppioni), 0) AS doppioni
                FROM lab_pianificazioni
                WHERE $1::timestamptz IS NULL OR iniziata_at >= $1
                GROUP BY 1, 2
            ),
            p AS (
                SELECT CASE WHEN pr.modello = 'baseline' THEN 'baseline' ELSE 'modello' END
                           AS proponente,
                       pr.hazard_type::text AS hazard,
                       count(*) FILTER (WHERE pr.deciso_da IS DISTINCT FROM 'broker') AS valide,
                       count(*) FILTER (WHERE pr.stato = 'accettata') AS accettate,
                       count(*) FILTER (WHERE pr.stato = 'rifiutata'
                                        AND pr.deciso_da NOT IN ('broker', 'planner'))
                           AS rifiutate_operatore,
                       count(e.id) FILTER (WHERE e.stato = 'finito') AS finite,
                       count(e.id) FILTER (WHERE e.decisione = 'GO') AS utili
                FROM lab_proposte pr
                LEFT JOIN esperimenti e ON e.id = pr.esperimento_id
                WHERE $1::timestamptz IS NULL OR pr.creata_at >= $1
                GROUP BY 1, 2
            )
            SELECT coalesce(s.proponente, p.proponente) AS proponente,
                   coalesce(s.hazard, p.hazard) AS hazard,
                   coalesce(s.sessioni, 0) AS sessioni,
                   coalesce(s.errori_chiamata, 0) AS errori_chiamata,
                   coalesce(s.fuori_contratto, 0) AS fuori_contratto,
                   coalesce(s.saltate, 0) AS saltate,
                   coalesce(s.richieste, 0) AS richieste,
                   coalesce(s.rifiutate_broker, 0) AS rifiutate_broker,
                   coalesce(s.doppioni, 0) AS doppioni,
                   coalesce(p.valide, 0) AS valide,
                   coalesce(p.accettate, 0) AS accettate,
                   coalesce(p.rifiutate_operatore, 0) AS rifiutate_operatore,
                   coalesce(p.finite, 0) AS finite,
                   coalesce(p.utili, 0) AS utili
            FROM s FULL JOIN p ON s.proponente = p.proponente AND s.hazard = p.hazard
            ORDER BY 2, 1
            """,
            da,
        )
        spesa = await conn.fetchrow(
            "SELECT coalesce(sum(costo_usd), 0) AS usd, coalesce(sum(input_tokens), 0) AS inp,"
            " coalesce(sum(output_tokens), 0) AS outp, count(*) AS chiamate FROM spesa_llm"
            " WHERE origine = 'Planner' AND ($1::timestamptz IS NULL OR registrata_at >= $1)",
            da,
        )
    out = [dict(r) for r in righe]
    for r in out:
        if r["proponente"] == "modello":
            r["chiamate_llm"] = int(spesa["chiamate"])
            r["token_input"] = int(spesa["inp"])
            r["token_output"] = int(spesa["outp"])
            r["costo_usd"] = float(spesa["usd"])
    return out


__all__ = ["confronto", "recenti_del_modello", "registra"]
