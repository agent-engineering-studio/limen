"""I candidati della raccolta dalla stampa (migrazione 084, #347)."""

from __future__ import annotations

import json
import re
import unicodedata
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncpg

from limen.core.models.hazard import HazardType
from limen.data.db import acquire


@dataclass(frozen=True, slots=True)
class Candidato:
    hazard: HazardType
    giorno: date
    parte: str
    luogo: str
    regione: str | None
    nomi_comuni: tuple[str, ...]
    fonti: tuple[dict[str, Any], ...]
    innesco: str = "ignoto"


@dataclass(frozen=True, slots=True)
class Salvato:
    """Il candidato come sta nel database: giorno, parte e luogo sono quelli
    della prima volta che è stato visto, non dell'ultimo titolo unito."""

    id: int
    fonti: tuple[dict[str, Any], ...]
    testate: int
    slug: str | None
    #: ``verificato`` solo a registrazione finita: con uno slug e un altro
    #: stato, la registrazione si è interrotta a metà e va ripresa.
    stato: str
    giorno: date
    parte: str
    luogo: str
    regione: str | None
    nomi_comuni: tuple[str, ...]


def aoi_della_regione(regione: str | None) -> str | None:
    """``Valle d'Aosta`` → ``it-valle-d-aosta``: l'id delle AOI regionali."""
    if not regione:
        return None
    ascii_ = unicodedata.normalize("NFKD", regione).encode("ascii", "ignore").decode()
    return "it-" + re.sub(r"[^a-z]+", "-", ascii_.lower()).strip("-")


def chiave_titolo(titolo: str) -> str:
    """Il titolo senza maiuscole, accenti e punteggiatura: un aggregatore che
    ricopia un articolo cambia solo quelli («finiti gli ultimi ritocchi: ora»
    diventa «finiti gli ultimi ritocchi | ora»)."""
    return _norma(titolo)


def conta_testate(fonti: tuple[dict[str, Any], ...]) -> int:
    """Le testate indipendenti: due titoli dello stesso giornale sono una
    fonte, e due testate con lo stesso titolo anche — un aggregatore che
    ricopia (il 20/11/2026 Zazoom era la terza testata per numero di titoli,
    tutti copie) o due giornali dello stesso gruppo con lo stesso articolo.
    Chi ha copiato una volta resta la stessa voce per tutto l'evento."""
    voce: dict[str, str] = {}

    def capo(t: str) -> str:
        while voce[t] != t:
            t = voce[t]
        return t

    di_chi: dict[str, str] = {}
    for f in fonti:
        if not f.get("testata"):
            continue
        testata = f["testata"].strip().casefold()
        voce.setdefault(testata, testata)
        chiave = chiave_titolo(f.get("titolo") or "")
        if chiave:
            voce[capo(testata)] = capo(di_chi.setdefault(chiave, testata))
    return len({capo(t) for t in voce})


async def risolvi_comuni(nomi: tuple[str, ...], regione: str | None) -> list[str]:
    """I codici ISTAT dei comuni nominati, o ``[]`` se uno non si risolve.

    Gli omonimi esistono (Castro, Peglio, Samone): con più comuni dello
    stesso nome vince quello della regione dell'evento, e senza regione il
    nome resta irrisolto. Con la regione, anche un nome unico deve starci: un
    deploy con poche regioni può avere solo il Castro lombardo, e un evento
    pugliese non è suo. Meglio un candidato in sospeso che una verità nel
    comune sbagliato.
    """
    aoi = aoi_della_regione(regione)
    codici: list[str] = []
    async with acquire() as conn:
        for nome in nomi:
            righe = await conn.fetch(
                "SELECT istat_code, aoi_id FROM comuni WHERE lower(name) = lower($1)", nome.strip()
            )
            scelti = [
                r["istat_code"]
                for r in righe
                if (r["aoi_id"] == aoi if aoi is not None else len(righe) == 1)
            ]
            if len(scelti) != 1:
                return []
            codici.append(scelti[0])
    return codici


def _norma(testo: str) -> str:
    ascii_ = unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", ascii_.lower()).strip()


def stesso_evento(
    c: Candidato, *, luogo: str, nomi_comuni: tuple[str, ...], fonti: list[dict[str, Any]]
) -> bool:
    """Due candidati dello stesso comune sono lo stesso evento solo se lo dice
    qualcosa di più del comune: un articolo in comune, lo stesso luogo, o un
    luogo che è solo il nome del comune. Due frane su due strade dello stesso
    paese, con un giornale ciascuna, non si confermano a vicenda; le seconde
    fonti di un evento arrivano dalla conferma del modello."""
    if {f["url"] for f in fonti} & {f["url"] for f in c.fonti}:
        return True
    generici = {_norma(n) for n in (*nomi_comuni, *c.nomi_comuni)}
    a, b = _norma(luogo), _norma(c.luogo)
    return a == b or a in generici or b in generici


async def fondi(c: Candidato) -> Salvato:
    """Inserisce il candidato o lo unisce a quello già visto: stesso pericolo,
    un comune in comune, giorno entro ±1, stessa regione, e lo stesso evento
    (``stesso_evento``). Le fonti si uniscono per URL."""
    nomi = [n.casefold() for n in c.nomi_comuni]
    async with acquire() as conn, conn.transaction():
        righe = await conn.fetch(
            """
            SELECT id, fonti, luogo, nomi_comuni FROM candidati_eventi
            WHERE hazard_type = $1::hazard_type
              AND giorno BETWEEN $2::date - 1 AND $2::date + 1
              AND (SELECT array_agg(lower(n)) FROM unnest(nomi_comuni) n) && $3::text[]
              -- Castro in Lombardia e Castro in Puglia non sono lo stesso evento.
              AND (regione IS NULL OR $4::text IS NULL OR lower(regione) = lower($4::text))
            ORDER BY visto_ultimo DESC
            FOR UPDATE
            """,
            c.hazard.value,
            c.giorno,
            nomi,
            c.regione,
        )
        riga = next(
            (
                r
                for r in righe
                if stesso_evento(
                    c,
                    luogo=r["luogo"],
                    nomi_comuni=tuple(r["nomi_comuni"]),
                    fonti=json.loads(r["fonti"]),
                )
            ),
            None,
        )
        fonti = list(c.fonti)
        if riga is not None:
            viste = {f["url"] for f in fonti}
            fonti = [f for f in json.loads(riga["fonti"]) if f["url"] not in viste] + fonti
        testate = conta_testate(tuple(fonti))
        if riga is None:
            salvato = await conn.fetchrow(
                """
                INSERT INTO candidati_eventi
                    (hazard_type, giorno, parte, luogo, regione, nomi_comuni, fonti, testate,
                     stato, innesco)
                VALUES ($1::hazard_type, $2, $3, $4, $5, $6, $7::jsonb, $8, 'una_testata', $9)
                RETURNING id, slug, stato, giorno, parte, luogo, regione, nomi_comuni
                """,
                c.hazard.value,
                c.giorno,
                c.parte,
                c.luogo,
                c.regione,
                list(c.nomi_comuni),
                json.dumps(fonti),
                testate,
                c.innesco,
            )
        else:
            salvato = await conn.fetchrow(
                """
                UPDATE candidati_eventi
                SET fonti = $2::jsonb, testate = $3, visto_ultimo = now(),
                    -- Il giorno resta quello della prima notizia: un titolo
                    -- del giorno dopo spesso data l'evento alla sua uscita.
                    -- La parte del giorno si prende solo se mancava.
                    parte = CASE WHEN parte = 'ignota' AND giorno = $4 THEN $5 ELSE parte END,
                    -- Una regione arrivata dopo scioglie un omonimo rimasto in sospeso.
                    regione = COALESCE(regione, $6),
                    -- Il primo titolo che dice l'innesco lo fissa.
                    innesco = CASE WHEN innesco = 'ignoto' THEN $7 ELSE innesco END
                WHERE id = $1
                RETURNING id, slug, stato, giorno, parte, luogo, regione, nomi_comuni
                """,
                riga["id"],
                json.dumps(fonti),
                testate,
                c.giorno,
                c.parte,
                c.regione,
                c.innesco,
            )
    assert salvato is not None
    return Salvato(
        id=salvato["id"],
        fonti=tuple(fonti),
        testate=testate,
        slug=salvato["slug"],
        stato=salvato["stato"],
        giorno=salvato["giorno"],
        parte=salvato["parte"],
        luogo=salvato["luogo"],
        regione=salvato["regione"],
        nomi_comuni=tuple(salvato["nomi_comuni"]),
    )


async def slug_di_un_altro(slug: str, id_: int) -> bool:
    """Lo slug l'ha già preso un altro candidato: un altro incidente lo stesso
    giorno nello stesso comune, non un fact check a mano."""
    async with acquire() as conn:
        return bool(
            await conn.fetchval(
                "SELECT 1 FROM candidati_eventi WHERE slug = $1 AND id <> $2", slug, id_
            )
        )


async def ha_omonimi(nome: str) -> bool:
    async with acquire() as conn:
        n = await conn.fetchval("SELECT count(*) FROM comuni WHERE lower(name) = lower($1)", nome)
    return bool(n and n > 1)


async def in_sospeso() -> list[tuple[HazardType, Salvato]]:
    """I candidati con uno slug prenotato e la registrazione non finita: si
    riprendono a ogni raccolta, anche se i loro titoli sono usciti dalla
    finestra delle notizie."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT hazard_type::text AS hazard, id, fonti, testate, slug, stato, giorno,
                   parte, luogo, regione, nomi_comuni
            FROM candidati_eventi
            WHERE slug IS NOT NULL AND stato <> 'verificato'
            ORDER BY id
            """
        )
    return [
        (
            HazardType(r["hazard"]),
            Salvato(
                id=r["id"],
                fonti=tuple(json.loads(r["fonti"])),
                testate=r["testate"],
                slug=r["slug"],
                stato=r["stato"],
                giorno=r["giorno"],
                parte=r["parte"],
                luogo=r["luogo"],
                regione=r["regione"],
                nomi_comuni=tuple(r["nomi_comuni"]),
            ),
        )
        for r in righe
    ]


async def prenota(id_: int, *, comuni: list[str], slug: str) -> None:
    """Lo slug al candidato prima di scrivere la verifica, senza cambiarne lo
    stato: se il giro si interrompe, il seguente lo riprende
    (``in_sospeso``), e un altro incidente non prende lo stesso slug."""
    async with acquire() as conn:
        await conn.execute(
            "UPDATE candidati_eventi SET comuni = $2, slug = $3 WHERE id = $1", id_, comuni, slug
        )


async def segna(
    id_: int,
    *,
    stato: str,
    comuni: list[str],
    slug: str | None,
    conn: asyncpg.Connection | None = None,
) -> None:
    async with nullcontext(conn) if conn else acquire() as c:
        await c.execute(
            "UPDATE candidati_eventi SET stato = $2, comuni = $3, slug = $4 WHERE id = $1",
            id_,
            stato,
            comuni,
            slug,
        )
