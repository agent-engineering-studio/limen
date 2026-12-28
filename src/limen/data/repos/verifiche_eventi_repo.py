"""Il registro delle verifiche (migrazione 074): ogni evento verificato, con la
misura di Limen congelata prima che la retention la cancelli."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol, Self

import asyncpg
from shapely.geometry import Point

from limen.core.catalogo_verita import configurazione
from limen.core.event_corrections import (
    Correction,
    VerificationOverlay,
    VerificationRef,
    outside_duplicate_targets,
    report_id,
    verification_overlays,
)
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.verifiche.esito import anticipo_sopra_fondo
from limen.data.db import acquire

log = get_logger(__name__)

#: L'esito di una verifica che non si conta: Limen non aveva il dato, o (con
#: una correzione di data o comune) la misura congelata guarda un altro evento.
NON_VERIFICABILE = "non_verificabile"


@dataclass(frozen=True, slots=True)
class VerificaEvento:
    slug: str
    hazard: HazardType
    esito: str
    evento_at: datetime
    precisione_ora: str
    luogo: str
    comuni: tuple[str, ...]
    misura: dict[str, Any]
    motivo: str | None = None
    regione: str | None = None
    punto: Point | None = None
    precisione_luogo: str | None = None
    fonti: tuple[dict[str, Any], ...] = ()


async def _scrivi(
    conn: asyncpg.Connection, v: VerificaEvento, *, riscrivi: bool = True
) -> asyncpg.Record | None:
    """Scrive la verifica; restituisce la riga (``geom``, ``precisione_luogo``), o
    ``None`` se lo slug c'è già e ``riscrivi`` è falso.

    Senza un punto dalla notizia vale il centroide dei comuni, a precisione
    P10 per un comune e P100 per più d'uno: è quello che ITALICA scrive per un
    evento localizzato al solo comune. Un comune fuori copertura lascia il
    punto vuoto.
    """
    m = v.misura
    precisione = v.precisione_luogo
    if v.punto is None:
        precisione = "P10" if len(v.comuni) == 1 else "P100"
    return await conn.fetchrow(
        """
        WITH p AS (
            SELECT COALESCE(
                ST_SetSRID($10::geometry, 4326),
                (SELECT ST_Centroid(ST_Collect(centroid)) FROM comuni
                 WHERE istat_code = ANY($9))
            ) AS g
        )
        INSERT INTO verifiche_eventi (
            slug, hazard_type, esito, motivo, evento_at, precisione_ora,
            luogo, regione, comuni, geom, precisione_luogo, fonti,
            anticipo_ore_moderato, anticipo_ore_alto, classe_prevista_max,
            fondo_classe_max, adesso_classe_max, misura
        )
        SELECT $1, $2::hazard_type, $3, $4, $5, $6, $7, $8, $9,
               p.g, CASE WHEN p.g IS NULL THEN NULL ELSE $11 END, $12::jsonb,
               $13, $14, $15, $16, $17, $18::jsonb
        FROM p
        ON CONFLICT (slug) DO UPDATE
        SET hazard_type           = EXCLUDED.hazard_type,
            esito                 = EXCLUDED.esito,
            motivo                = EXCLUDED.motivo,
            evento_at             = EXCLUDED.evento_at,
            precisione_ora        = EXCLUDED.precisione_ora,
            luogo                 = EXCLUDED.luogo,
            regione               = EXCLUDED.regione,
            comuni                = EXCLUDED.comuni,
            geom                  = EXCLUDED.geom,
            precisione_luogo      = EXCLUDED.precisione_luogo,
            fonti                 = EXCLUDED.fonti,
            anticipo_ore_moderato = EXCLUDED.anticipo_ore_moderato,
            anticipo_ore_alto     = EXCLUDED.anticipo_ore_alto,
            classe_prevista_max   = EXCLUDED.classe_prevista_max,
            fondo_classe_max      = EXCLUDED.fondo_classe_max,
            adesso_classe_max     = EXCLUDED.adesso_classe_max,
            misura                = EXCLUDED.misura,
            aggiornato_at         = now()
        WHERE $19::boolean
        RETURNING geom, precisione_luogo
        """,
        v.slug,
        v.hazard.value,
        v.esito,
        v.motivo,
        v.evento_at,
        v.precisione_ora,
        v.luogo,
        v.regione,
        list(v.comuni),
        v.punto,
        precisione,
        json.dumps(list(v.fonti)),
        m.get("anticipo_ore_moderato"),
        m.get("anticipo_ore_alto"),
        m.get("classe_prevista_max"),
        m.get("fondo_classe_max"),
        m.get("adesso_classe_max"),
        json.dumps(m, default=str),
        riscrivi,
    )


def _punto(row: asyncpg.Record | None) -> tuple[Point, str] | None:
    """Il punto registrato e la sua precisione."""
    if row is None or not isinstance(row["geom"], Point):
        return None
    return row["geom"], str(row["precisione_luogo"])


async def _gia(conn: asyncpg.Connection, v: VerificaEvento) -> str | None:
    """Lo slug di una verifica dello stesso evento: stesso pericolo, un comune in
    comune e un giorno italiano entro ±1; ``None`` se non c'è."""
    slug = await conn.fetchval(
        """
        SELECT slug FROM verifiche_eventi
        WHERE slug = $1
           OR (hazard_type = $2::hazard_type AND comuni && $3::text[]
               AND abs((evento_at AT TIME ZONE 'Europe/Rome')::date
                       - ($4::timestamptz AT TIME ZONE 'Europe/Rome')::date) <= 1)
        ORDER BY slug = $1 DESC, verificato_at
        LIMIT 1
        """,
        v.slug,
        v.hazard.value,
        list(v.comuni),
        v.evento_at,
    )
    return None if slug is None else str(slug)


async def upsert(v: VerificaEvento) -> tuple[Point, str] | None:
    """Scrive o aggiorna la verifica (vedi ``_scrivi``)."""
    async with acquire() as conn:
        return _punto(await _scrivi(conn, v))


async def inserisci_se_manca(
    conn: asyncpg.Connection, v: VerificaEvento
) -> tuple[bool, tuple[Point, str] | None]:
    """Scrive la verifica solo se lo slug è libero: ``(scritta, punto)``."""
    row = await _scrivi(conn, v, riscrivi=False)
    return row is not None, _punto(row)


async def inserisci_nuovo(v: VerificaEvento) -> tuple[str | None, tuple[Point, str] | None]:
    """Scrive la verifica solo se l'evento non c'è: ``(slug già presente, punto)``.

    Controllo e scrittura stanno in una transazione, una alla volta per pericolo:
    due registrazioni insieme non riscrivono e non raddoppiano un evento.
    """
    async with acquire() as conn, conn.transaction():
        await conn.execute(
            "SELECT pg_advisory_xact_lock(hashtext('verifiche_eventi:' || $1))", v.hazard.value
        )
        if (gia := await _gia(conn, v)) is not None:
            return gia, None
        return None, _punto(await _scrivi(conn, v))


async def esiste(slug: str) -> bool:
    async with acquire() as conn:
        return bool(await conn.fetchval("SELECT 1 FROM verifiche_eventi WHERE slug = $1", slug))


async def comuni_noti(codici: list[str]) -> set[str]:
    """I codici ISTAT fra ``codici`` che Limen conosce."""
    async with acquire() as conn:
        rows = await conn.fetch(
            "SELECT istat_code FROM comuni WHERE istat_code = ANY($1::text[])", codici
        )
    return {str(r["istat_code"]) for r in rows}


async def count_by_esito() -> dict[str, int]:
    async with acquire() as conn:
        rows = await conn.fetch("SELECT esito, count(*)::int AS n FROM verifiche_eventi GROUP BY 1")
    return {str(r["esito"]): int(r["n"]) for r in rows}


@dataclass(frozen=True, slots=True)
class RigaVerifica:
    """Una verifica come la legge il report: le colonne, non la misura intera."""

    slug: str
    hazard: HazardType
    esito: str
    evento_at: datetime
    luogo: str
    anticipo_ore_moderato: int | None
    anticipo_ore_alto: int | None
    classe_prevista_max: str | None
    fondo_classe_max: str | None
    fondo_giorni_moderato: int | None
    #: Dalla prima corsa sopra il fondo (`anticipo_sopra_fondo`): l'anticipo
    #: del report, che le soglie grezze sopra gonfierebbero.
    anticipo_sopra_fondo_ore: int | None = None
    #: I codici ISTAT dei comuni dell'evento (#891: il cancello conta comuni).
    comuni: tuple[str, ...] = ()
    #: T1-T3: quanto è nota l'ora (la tolleranza della misura per comune, #978).
    precisione_ora: str | None = None

    def stale(self, evento_at: datetime, comuni: tuple[str, ...]) -> RigaVerifica:
        return replace(
            self,
            evento_at=evento_at,
            comuni=comuni,
            esito=NON_VERIFICABILE,
            anticipo_ore_moderato=None,
            anticipo_ore_alto=None,
            classe_prevista_max=None,
            fondo_classe_max=None,
            fondo_giorni_moderato=None,
            anticipo_sopra_fondo_ore=None,
        )


def _sopra(misura: dict[str, Any]) -> int | None:
    # Una misura di una verifica vecchia può non avere `evento`: niente anticipo.
    if "evento" not in misura:
        return None
    sopra = anticipo_sopra_fondo(misura)
    return round(sopra[0]) if sopra else None


async def elenca(*, dal: datetime | None = None, al: datetime | None = None) -> list[RigaVerifica]:
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT slug, hazard_type::text AS hazard, esito, evento_at, luogo,
                   anticipo_ore_moderato, anticipo_ore_alto, classe_prevista_max,
                   fondo_classe_max, (misura->>'fondo_giorni_moderato')::int AS fondo_giorni,
                   misura, comuni, precisione_ora
            FROM verifiche_eventi
            WHERE ($1::timestamptz IS NULL OR evento_at >= $1)
              AND ($2::timestamptz IS NULL OR evento_at <= $2)
            ORDER BY hazard_type, evento_at
            """,
            dal,
            al,
        )
    return [
        RigaVerifica(
            slug=str(r["slug"]),
            hazard=HazardType(r["hazard"]),
            esito=str(r["esito"]),
            evento_at=r["evento_at"],
            luogo=str(r["luogo"]),
            anticipo_ore_moderato=r["anticipo_ore_moderato"],
            anticipo_ore_alto=r["anticipo_ore_alto"],
            classe_prevista_max=r["classe_prevista_max"],
            fondo_classe_max=r["fondo_classe_max"],
            fondo_giorni_moderato=r["fondo_giorni"],
            anticipo_sopra_fondo_ore=_sopra(json.loads(r["misura"])),
            comuni=tuple(r["comuni"] or ()),
            precisione_ora=r["precisione_ora"],
        )
        for r in rows
    ]


# --- le verifiche attraverso le correzioni (event_corrections) -------------


class Verifica(Protocol):
    """Una riga del registro letta da chi misura: quanto serve alle correzioni."""

    @property
    def slug(self) -> str: ...
    @property
    def hazard(self) -> HazardType: ...
    @property
    def evento_at(self) -> datetime: ...
    @property
    def comuni(self) -> tuple[str, ...]: ...
    @property
    def precisione_ora(self) -> str | None: ...

    def stale(self, evento_at: datetime, comuni: tuple[str, ...]) -> Self:
        """La riga con data e comuni corretti, ``non_verificabile`` e senza misura."""
        ...


def _refs(righe: Sequence[Verifica]) -> list[VerificationRef]:
    return [
        VerificationRef(r.slug, r.hazard, r.evento_at, r.comuni, r.precisione_ora) for r in righe
    ]


def overlays_of(
    righe: Sequence[Verifica],
    corrections: Sequence[Correction],
    external: Mapping[HazardType, Collection[str]] | None = None,
) -> dict[str, VerificationOverlay]:
    """Per slug, cosa fanno le correzioni alle verifiche ``righe``.

    ``external``: gli eventi di altri registri a cui una verifica è stata
    dichiarata doppione e che ci sono ancora (:func:`external_targets`)."""
    return verification_overlays(_refs(righe), configurazione(), corrections, external=external)


async def external_targets(
    righe: Sequence[Verifica], corrections: Sequence[Correction]
) -> dict[HazardType, frozenset[str]]:
    """Per pericolo, gli eventi di un altro registro (ITALICA, EMS, catasti, …) a
    cui una verifica è doppione per una correzione, e che il catalogo ha ancora.

    Legge le segnalazioni del catalogo solo se una correzione lo chiede: senza
    doppioni fuori dalle verifiche torna vuoto senza toccare il database."""
    wanted = outside_duplicate_targets(_refs(righe), corrections)
    if not wanted:
        return {}
    from limen.data.repos import catalogo_verita_repo

    async with acquire() as conn, conn.transaction(readonly=True):
        reports = await catalogo_verita_repo.segnalazioni(conn)
    present = {(r.hazard, report_id(r)) for r in reports}
    out = {h: frozenset(t for t in ids if (h, t) in present) for h, ids in wanted.items()}
    return {h: ids for h, ids in out.items() if ids}


async def overlays_for(
    righe: Sequence[Verifica], corrections: Sequence[Correction]
) -> dict[str, VerificationOverlay]:
    """:func:`overlays_of` con i doppioni verso gli altri registri risolti."""
    return overlays_of(righe, corrections, await external_targets(righe, corrections))


def corrected[V: Verifica](
    righe: Sequence[V],
    overlays: dict[str, VerificationOverlay],
    *,
    dal: datetime | None = None,
    al: datetime | None = None,
) -> list[V]:
    """Pure: le verifiche attraverso le correzioni, nella finestra ``[dal, al]``.

    Un doppione esce (conta il suo evento); una verifica con data o comuni
    corretti prende i valori corretti e diventa ``non_verificabile``, con la
    misura svuotata: quella congelata guardava un altro giorno o un altro
    comune, e contarla direbbe un anticipo che nessuno ha misurato. La
    finestra vale sulla data corretta; l'ordine è quello di ``righe``,
    riordinato per data dentro ogni pericolo. Senza correzioni le righe sono
    quelle della finestra, tali e quali."""
    out: list[V] = []
    for r in righe:
        ov = overlays.get(r.slug)
        if ov is not None:
            if ov.merged:
                continue
            r = r.stale(
                ov.occurred_at or r.evento_at, ov.comuni if ov.comuni is not None else r.comuni
            )
        if (dal is None or r.evento_at >= dal) and (al is None or r.evento_at <= al):
            out.append(r)
    if not overlays:
        return out
    rank = {h: i for i, h in enumerate(dict.fromkeys(r.hazard for r in righe))}
    return sorted(out, key=lambda r: (rank[r.hazard], r.evento_at))


async def _corrections() -> list[Correction]:
    from limen.data.repos import event_corrections_repo

    async with acquire() as conn, conn.transaction(readonly=True):
        corrections, invalid = await event_corrections_repo.load(conn)
    if invalid:
        log.warning("verifiche_eventi.corrections_invalid", ids=invalid)
    return corrections


async def elenca_corrette(
    *, dal: datetime | None = None, al: datetime | None = None
) -> list[RigaVerifica]:
    """Le verifiche della finestra attraverso ``event_corrections`` (#866).

    Senza correzioni è :func:`elenca`; con, si leggono tutte, perché una data
    corretta può portare una verifica dentro la finestra."""
    corrections = await _corrections()
    if not corrections:
        return await elenca(dal=dal, al=al)
    righe = await elenca()
    return corrected(righe, await overlays_for(righe, corrections), dal=dal, al=al)


async def per_territorio_corrette(hazard: HazardType) -> list[RigaTerritorio]:
    """:func:`per_territorio` attraverso ``event_corrections`` (#866)."""
    righe = await per_territorio(hazard)
    corrections = await _corrections()
    if not corrections:
        return righe
    return corrected(righe, await overlays_for(righe, corrections))


async def load_corrections() -> list[Correction]:
    """Le correzioni in vigore (``event_corrections``), lette in sola lettura."""
    return await _corrections()


@dataclass(frozen=True, slots=True)
class VerificationSubstitutes:
    """Le verifiche toccate da una correzione, come le legge una query SQL.

    ``excluded``: gli slug da togliere dalla tabella. Le altre colonne, in
    parallelo, sono le righe che rientrano con data e comuni corretti (i
    comuni separati da virgola: un array di array non passa da ``unnest``).
    Un doppione è in ``excluded`` e non rientra."""

    excluded: list[str]
    slugs: list[str]
    hazards: list[str]
    times: list[datetime]
    comuni: list[str]


def substitutes_of(
    righe: Sequence[Verifica], overlays: dict[str, VerificationOverlay]
) -> VerificationSubstitutes:
    """Pure: le sostituzioni SQL delle verifiche che ``overlays`` tocca."""
    out = VerificationSubstitutes([], [], [], [], [])
    for r in righe:
        ov = overlays.get(r.slug)
        if ov is None:
            continue
        out.excluded.append(r.slug)
        if ov.merged:
            continue
        out.slugs.append(r.slug)
        out.hazards.append(r.hazard.value)
        out.times.append(ov.occurred_at or r.evento_at)
        out.comuni.append(",".join(ov.comuni if ov.comuni is not None else r.comuni))
    return out


async def verification_substitutes() -> VerificationSubstitutes | None:
    """Le sostituzioni di oggi; ``None`` senza correzioni che tocchino una verifica."""
    corrections = await _corrections()
    if not corrections:
        return None
    righe = await elenca()
    overlays = await overlays_for(righe, corrections)
    return substitutes_of(righe, overlays) if overlays else None


#: ``verifiche_eventi <alias>`` in una query: l'alias è obbligatorio, così la
#: sottoquery corretta prende il suo posto.
_TABLE = re.compile(r"\bverifiche_eventi(?=\s+[a-z_]+\b)")

_SQL_CORRECTED = """(
    SELECT t.slug, t.hazard_type, t.evento_at, t.comuni
    FROM verifiche_eventi t WHERE t.slug <> ALL(${p0}::text[])
    UNION ALL
    SELECT x.slug, x.hazard::hazard_type, x.evento_at, string_to_array(x.comuni, ',')
    FROM unnest(${p1}::text[], ${p2}::text[], ${p3}::timestamptz[], ${p4}::text[])
         AS x(slug, hazard, evento_at, comuni)
)"""


def overlaid_verifications(
    sql: str, subs: VerificationSubstitutes | None, first_param: int
) -> tuple[str, list[object]]:
    """``sql`` che legge ``verifiche_eventi`` attraverso le correzioni, e i
    parametri da aggiungere in coda (da ``$first_param``).

    La sottoquery ha solo ``slug``, ``hazard_type``, ``evento_at`` e
    ``comuni``: serve a chi chiede se un evento noto c'era, in quale comune e
    quando, non a chi legge la misura congelata. Senza sostituzioni la query
    e gli argomenti sono quelli di prima, tali e quali."""
    if subs is None or not subs.excluded:
        return sql, []
    sub = _SQL_CORRECTED.format(**{f"p{i}": first_param + i for i in range(5)})
    params: list[object] = [subs.excluded, subs.slugs, subs.hazards, subs.times, subs.comuni]
    out, n = _TABLE.subn(lambda _m: sub, sql)
    if n == 0:
        # Una query senza alias resterebbe grezza in silenzio: è un errore di codice.
        raise ValueError("verifiche_eventi senza alias: la query non passa dalle correzioni")
    return out, params


@dataclass(frozen=True, slots=True)
class RelocatedPoint:
    """Il punto di una verifica col comune corretto: il centroide della cella
    del comune più vicina al punto registrato (come ``overlay_event_cells``)."""

    lon: float
    lat: float
    aoi_id: str | None


async def relocate(moves: dict[str, str]) -> dict[str, RelocatedPoint]:
    """Per slug, il punto nel comune corretto ``moves[slug]``."""
    if not moves:
        return {}
    slugs = sorted(moves)
    async with acquire() as conn, conn.transaction(readonly=True):
        rows = await conn.fetch(
            """
            SELECT u.slug, c.aoi_id,
                   ST_X(ST_Centroid(g.geom)) AS lon, ST_Y(ST_Centroid(g.geom)) AS lat
            FROM unnest($1::text[], $2::text[]) AS u(slug, istat)
            JOIN verifiche_eventi v ON v.slug = u.slug
            JOIN comuni c ON c.istat_code = u.istat
            CROSS JOIN LATERAL (
                SELECT g.geom FROM grid_cells g
                WHERE ST_Intersects(g.geom, c.geom)
                ORDER BY g.geom <-> v.geom, g.id LIMIT 1
            ) g
            """,
            slugs,
            [moves[s] for s in slugs],
        )
    return {
        str(r["slug"]): RelocatedPoint(float(r["lon"]), float(r["lat"]), r["aoi_id"]) for r in rows
    }


@dataclass(frozen=True, slots=True)
class RigaTerritorio:
    """Una verifica con la regione in cui cade il suo punto (``aoi`` di tipo regione)."""

    aoi_id: str | None
    evento_at: datetime
    esito: str
    fondo_classe_max: str | None
    anticipo_sopra_fondo_ore: int | None
    #: Per leggere le correzioni (``event_corrections``) della verifica.
    slug: str = ""
    hazard: HazardType = HazardType.LANDSLIDE
    comuni: tuple[str, ...] = ()
    precisione_ora: str | None = None

    def stale(self, evento_at: datetime, comuni: tuple[str, ...]) -> RigaTerritorio:
        return replace(
            self,
            evento_at=evento_at,
            comuni=comuni,
            esito=NON_VERIFICABILE,
            fondo_classe_max=None,
            anticipo_sopra_fondo_ore=None,
        )


async def per_territorio(hazard: HazardType) -> list[RigaTerritorio]:
    """Le verifiche di un pericolo con la regione del punto, dalla più vecchia.

    La regione si prende dalla geometria e non dalla colonna ``regione``, che è
    testo libero della fonte. Un punto fuori da ogni regione ha ``aoi_id`` vuoto."""
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT v.esito, v.evento_at, v.fondo_classe_max, v.misura, v.slug, v.comuni,
                   v.precisione_ora,
                   (SELECT a.id FROM aoi a
                    WHERE a.kind = 'region' AND ST_Intersects(a.geom, v.geom)
                    ORDER BY a.id LIMIT 1) AS aoi_id
            FROM verifiche_eventi v
            WHERE v.hazard_type = $1::hazard_type
            ORDER BY v.evento_at
            """,
            hazard.value,
        )
    return [
        RigaTerritorio(
            aoi_id=r["aoi_id"],
            evento_at=r["evento_at"],
            esito=str(r["esito"]),
            fondo_classe_max=r["fondo_classe_max"],
            anticipo_sopra_fondo_ore=_sopra(json.loads(r["misura"])),
            slug=str(r["slug"]),
            hazard=hazard,
            comuni=tuple(r["comuni"] or ()),
            precisione_ora=r["precisione_ora"],
        )
        for r in rows
    ]


async def regioni() -> list[tuple[str, str]]:
    """Le regioni (``aoi`` di tipo regione): id e nome, in ordine di nome."""
    async with acquire() as conn:
        rows = await conn.fetch("SELECT id, name FROM aoi WHERE kind = 'region' ORDER BY name")
    return [(str(r["id"]), str(r["name"])) for r in rows]


def _url_fonti(fonti: Any) -> list[str]:
    if isinstance(fonti, str):  # asyncpg restituisce jsonb come testo
        fonti = json.loads(fonti)
    return [
        str(f["url"])
        for f in fonti
        if isinstance(f, dict) and str(f.get("url", "")).startswith(("http://", "https://"))
    ]


async def per_comune(istat_code: str, *, dal: datetime, al: datetime) -> list[dict[str, Any]]:
    """Le verifiche che toccano un comune in una finestra, le più recenti prima.

    Per la situazione del comune (#768): solo ciò che si cita — pericolo,
    esito, quando, dove e gli indirizzi delle fonti — non la misura intera.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT slug, hazard_type::text AS hazard, esito, evento_at, luogo, fonti
            FROM verifiche_eventi
            WHERE $1 = ANY(comuni) AND evento_at >= $2 AND evento_at <= $3
            ORDER BY evento_at DESC
            LIMIT 50
            """,
            istat_code,
            dal,
            al,
        )
    return [
        {
            "slug": str(r["slug"]),
            "hazard": str(r["hazard"]),
            "esito": str(r["esito"]),
            "evento_at": r["evento_at"],
            "luogo": str(r["luogo"]),
            "source_urls": _url_fonti(r["fonti"]),
        }
        for r in rows
    ]
