"""Le spiegazioni dell'AI per (regione, pericolo, lingua) — migrazioni 064 e 073."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from limen.config.settings import get_settings
from limen.core.models.hazard import HazardType
from limen.data.db import acquire


@dataclass(frozen=True, slots=True)
class Spiegazione:
    aoi_id: str
    hazard: HazardType
    run_id: int
    livello: str
    scritta: datetime
    modello: str
    ripiego: bool
    testo: str
    analisi: dict[str, Any] | None
    lingua: str = "it"
    fedelta: dict[str, Any] | None = None


async def scrivi(
    *,
    aoi_id: str,
    hazard: HazardType,
    run_id: int,
    livello: str,
    modello: str,
    ripiego: bool,
    testo: str,
    analisi: dict[str, Any] | None,
    ingresso: str | None = None,
    lingua: str = "it",
) -> None:
    async with acquire() as conn:
        await conn.execute(
            """
            INSERT INTO spiegazioni_regione
                (aoi_id, hazard_type, run_id, livello, scritta, modello, ripiego, testo, analisi,
                 ingresso, lingua)
            VALUES ($1, $2, $3, $4, now(), $5, $6, $7, $8::jsonb, $9, $10)
            ON CONFLICT (aoi_id, hazard_type, lingua) DO UPDATE SET
                run_id = EXCLUDED.run_id,
                livello = EXCLUDED.livello,
                scritta = EXCLUDED.scritta,
                modello = EXCLUDED.modello,
                ripiego = EXCLUDED.ripiego,
                testo = EXCLUDED.testo,
                analisi = EXCLUDED.analisi,
                ingresso = EXCLUDED.ingresso,
                -- Il verdetto era sul testo di prima.
                fedelta = NULL,
                fedelta_at = NULL
            """,
            aoi_id,
            hazard.value,
            run_id,
            livello,
            modello,
            ripiego,
            testo,
            json.dumps(analisi, default=str) if analisi is not None else None,
            ingresso,
            lingua,
        )


_COLONNE = (
    "aoi_id, hazard_type, run_id, livello, scritta, modello, ripiego, testo, analisi, lingua,"
    " fedelta"
)


async def leggi(aoi_id: str, hazard: HazardType, lingua: str = "it") -> Spiegazione | None:
    async with acquire() as conn:
        row = await conn.fetchrow(
            f"""
            SELECT {_COLONNE}
            FROM spiegazioni_regione
            WHERE aoi_id = $1 AND hazard_type = $2 AND lingua = $3
            """,
            aoi_id,
            hazard.value,
            lingua,
        )
    return _da_riga(row) if row is not None else None


async def classi_attuali() -> dict[tuple[str, HazardType], str]:
    """La classe della cella peggiore, per ogni regione e pericolo, in una lettura sola."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT g.aoi_id, lr.hazard_type::text AS hazard,
                   (array_agg(lr.class::text ORDER BY lr.score DESC))[1] AS classe
            FROM latest_risk lr JOIN grid_cells g ON g.id = lr.cell_id
            WHERE COALESCE(lr.measured, true) AND lr.score IS NOT NULL
            GROUP BY 1, 2
            """
        )
    return {(str(r["aoi_id"]), HazardType(r["hazard"])): str(r["classe"]) for r in righe}


async def classe_attuale(aoi_id: str, hazard: HazardType) -> str | None:
    """La classe della cella peggiore della regione adesso; ``None`` se non è misurata."""
    async with acquire() as conn:
        classe: str | None = await conn.fetchval(
            """
            SELECT lr.class::text FROM latest_risk lr JOIN grid_cells g ON g.id = lr.cell_id
            WHERE g.aoi_id = $1 AND lr.hazard_type = $2
              AND COALESCE(lr.measured, true) AND lr.score IS NOT NULL
            ORDER BY lr.score DESC LIMIT 1
            """,
            aoi_id,
            hazard.value,
        )
    return classe


def scaduta(scritta: datetime) -> bool:
    """Passata l'età in cui un testo va riscritto, non si mostra più."""
    return datetime.now(UTC) - scritta > timedelta(hours=get_settings().llm.briefing_min_hours)


async def leggi_attuale(aoi_id: str, hazard: HazardType) -> Spiegazione | None:
    """La spiegazione dell'AI, solo se è fresca e parla della classe di adesso.

    Un testo scritto quando la regione era calma, letto quando non lo è più,
    rassicura a torto; uno di ieri racconta la pioggia di ieri. Al loro posto si
    mostra quello deterministico.
    """
    s = await leggi(aoi_id, hazard)
    if s is None or s.ripiego or scaduta(s.scritta):
        return None
    if s.livello != await classe_attuale(aoi_id, hazard):
        return None
    return s


async def non_fedeli() -> dict[tuple[str, str], tuple[int, str]]:
    """``(regione, pericolo)`` → ``(run_id, livello)`` dei racconti con verdetto «non fedele».

    Il verdetto `null` (nessun giudizio) non è qui: non blocca niente.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT aoi_id, hazard_type, run_id, livello
            FROM spiegazioni_regione
            WHERE lingua = 'it' AND NOT ripiego AND fedelta ->> 'fedele' = 'false'
            """
        )
    return {
        (str(r["aoi_id"]), str(r["hazard_type"])): (int(r["run_id"]), str(r["livello"]))
        for r in rows
    }


async def ripiego_per_infedelta(marca: str) -> dict[tuple[str, str], tuple[int, str]]:
    """Come :func:`non_fedeli`, per i ripiego scritti dopo un secondo verdetto «non fedele».

    ``marca`` è la chiave in `analisi` che li distingue da un ripiego per
    modello assente, che invece si riprova al tick dopo.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT aoi_id, hazard_type, run_id, livello
            FROM spiegazioni_regione
            WHERE lingua = 'it' AND ripiego AND analisi ->> $1 = 'true'
            """,
            marca,
        )
    return {
        (str(r["aoi_id"]), str(r["hazard_type"])): (int(r["run_id"]), str(r["livello"]))
        for r in rows
    }


async def da_tradurre(lingua: str, *, limite: int) -> list[Spiegazione]:
    """Le spiegazioni italiane dell'AI senza una traduzione in ``lingua``
    scritta dopo di loro: le nuove, e quelle riscritte dall'ultima traduzione.

    Una traduzione fallita lascia comunque una riga (il ripiego deterministico),
    quindi non si riprova a ogni tick: si riprova quando l'italiano cambia.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            f"""
            SELECT {", ".join("it." + c.strip() for c in _COLONNE.split(","))}
            FROM spiegazioni_regione it
            LEFT JOIN spiegazioni_regione tr
              ON tr.aoi_id = it.aoi_id AND tr.hazard_type = it.hazard_type AND tr.lingua = $1
            WHERE it.lingua = 'it' AND NOT it.ripiego
              AND (tr.scritta IS NULL OR tr.scritta < it.scritta)
            ORDER BY it.scritta DESC
            LIMIT $2
            """,
            lingua,
            limite,
        )
    return [_da_riga(r) for r in rows]


def _da_riga(row: Any) -> Spiegazione:
    analisi = row["analisi"]
    if isinstance(analisi, str):
        analisi = json.loads(analisi)
    fedelta = row["fedelta"]
    if isinstance(fedelta, str):
        fedelta = json.loads(fedelta)
    return Spiegazione(
        aoi_id=str(row["aoi_id"]),
        hazard=HazardType(row["hazard_type"]),
        run_id=int(row["run_id"]),
        livello=str(row["livello"]),
        scritta=row["scritta"],
        modello=str(row["modello"]),
        ripiego=bool(row["ripiego"]),
        testo=str(row["testo"]),
        analisi=analisi,
        lingua=str(row["lingua"]),
        fedelta=fedelta,
    )


async def recenti(hours: int) -> dict[tuple[str, str], str]:
    """``(regione, pericolo) → classe`` delle spiegazioni scritte dall'AI
    nelle ultime ``hours`` ore. Un ripiego non conta: va riprovato."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT aoi_id, hazard_type, livello
            FROM spiegazioni_regione
            WHERE lingua = 'it' AND NOT ripiego AND scritta > now() - make_interval(hours => $1)
            """,
            hours,
        )
    return {(str(r["aoi_id"]), str(r["hazard_type"])): str(r["livello"]) for r in rows}


@dataclass(frozen=True, slots=True)
class QuotaRipiego:
    """Quanti testi italiani sono stati scritti nelle ultime ore, e quanti di
    ripiego (#488): una chiave rifiutata lascia la mappa con i testi
    deterministici senza che niente lo dica."""

    testi: int
    ripiego: int
    ultimo_dall_ai: datetime | None


async def quota_ripiego(hours: int) -> QuotaRipiego:
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT count(*) FILTER (WHERE scritta > now() - make_interval(hours => $1)) AS testi,
                   count(*) FILTER (WHERE ripiego
                                      AND scritta > now() - make_interval(hours => $1)) AS ripiego,
                   max(scritta) FILTER (WHERE NOT ripiego) AS ultimo_dall_ai
            FROM spiegazioni_regione
            WHERE lingua = 'it'
            """,
            hours,
        )
    assert row is not None
    return QuotaRipiego(
        testi=int(row["testi"]),
        ripiego=int(row["ripiego"]),
        ultimo_dall_ai=row["ultimo_dall_ai"],
    )


@dataclass(frozen=True, slots=True)
class DaGiudicare:
    aoi_id: str
    hazard: HazardType
    scritta: datetime
    modello: str
    testo: str
    ingresso: str


async def da_giudicare(*, hours: int, limite: int) -> list[DaGiudicare]:
    """Un campione **casuale** delle spiegazioni dell'AI non ancora giudicate.

    Casuale e non «le più recenti», per la stessa ragione di `review-alerts`:
    le spiegazioni di una stessa ora raccontano lo stesso fronte meteo, e un
    campione correlato misurerebbe un temporale, non il modello. Solo quelle
    con `ingresso`: senza i dati da cui sono nate non c'è niente contro cui
    confrontarle.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT aoi_id, hazard_type, scritta, modello, testo, ingresso
            FROM spiegazioni_regione
            WHERE lingua = 'it'
              AND NOT ripiego
              AND ingresso IS NOT NULL
              AND fedelta IS NULL
              AND scritta > now() - make_interval(hours => $1)
            ORDER BY random()
            LIMIT $2
            """,
            hours,
            limite,
        )
    return [
        DaGiudicare(
            aoi_id=str(r["aoi_id"]),
            hazard=HazardType(r["hazard_type"]),
            scritta=r["scritta"],
            modello=str(r["modello"]),
            testo=str(r["testo"]),
            ingresso=str(r["ingresso"]),
        )
        for r in rows
    ]


async def scrivi_fedelta(
    *, aoi_id: str, hazard: HazardType, scritta: datetime, fedelta: dict[str, Any]
) -> bool:
    """Il verdetto, solo se la spiegazione è ancora quella giudicata.

    Un controllo con un modello lento dura minuti: se nel frattempo
    `briefing_enrichment` ha riscritto il testo, il verdetto parlerebbe di un
    testo che non c'è più. Ritorna ``False`` in quel caso.
    """
    async with acquire() as conn:
        esito = await conn.execute(
            """
            UPDATE spiegazioni_regione
            SET fedelta = $4::jsonb, fedelta_at = now()
            WHERE aoi_id = $1 AND hazard_type = $2 AND scritta = $3 AND lingua = 'it'
            """,
            aoi_id,
            hazard.value,
            scritta,
            json.dumps(fedelta, default=str),
        )
    return str(esito).endswith(" 1")
