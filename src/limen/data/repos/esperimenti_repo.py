"""Il registro degli esperimenti del laboratorio (#834, migrazione 107).

La coda la scrive `limen lab add`, la consuma il container `limen-lab`
una riga alla volta, la legge la pagina `#/laboratorio`. La decisione GO/NO-GO
la scrive solo `limen lab decide`: nessun codice qui la deriva dalle metriche.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from limen.core import lab_scheduler
from limen.core.command_names import canonical_arguments, canonical_command
from limen.core.lab import identita
from limen.core.lab_fingerprint import PastRun
from limen.data.db import acquire

STATI = ("in_coda", "in_corso", "finito", "fallito", "annullato")
DECISIONI = ("GO", "NO-GO", "INCONCLUSIVE")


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
    identita: str | None = None
    #: Quante volte è partita dalla migrazione 108; 0 = mai, o prima di allora.
    tentativo: int = 0
    runner: str | None = None
    battito_at: datetime | None = None
    #: I nomi delle corse che devono essere finite prima di questa (#876).
    dipende_da: tuple[str, ...] = ()
    #: Da quando aspetta in coda; ``None`` = dalla creazione (#876).
    in_coda_da: datetime | None = None


@dataclass(frozen=True, slots=True)
class Tentativo:
    """Una corsa di un esperimento (#871): chiusa, non si riscrive."""

    esperimento_id: int
    numero: int
    stato: str
    runner: str
    iniziato_at: datetime
    finito_at: datetime | None
    cartella: str
    commit_sha: str | None
    codice_uscita: int | None
    errore: str | None
    metriche: dict[str, Any] | None
    provenienza: dict[str, Any] | None
    risorse: dict[str, Any] | None


_COLONNE = """
    id, nome, descrizione, hazard_type::text AS hazard_type, comando, parametri,
    argomenti, issue, stato, priorita, creato_at, iniziato_at, finito_at, avanzamento, metriche,
    provenienza, errore, decisione, decisione_nota, decisione_at,
    identita, tentativo, runner, battito_at, dipende_da, in_coda_da
"""


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _da_riga(r: Any, *, report: bool = False) -> Esperimento:
    return Esperimento(
        id=r["id"],
        nome=r["nome"],
        descrizione=r["descrizione"],
        hazard_type=r["hazard_type"],
        comando=canonical_command(r["comando"]),
        parametri=_json(r["parametri"]) or {},
        argomenti=canonical_arguments(r["comando"], r["argomenti"]),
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
        identita=r["identita"],
        tentativo=r["tentativo"],
        runner=r["runner"],
        battito_at=r["battito_at"],
        dipende_da=tuple(r["dipende_da"] or ()),
        in_coda_da=r["in_coda_da"],
    )


_INSERISCI = """
    INSERT INTO esperimenti
        (nome, descrizione, hazard_type, comando, parametri, argomenti, issue, priorita,
         identita, dipende_da, in_coda_da, fingerprint, fingerprint_inputs)
    VALUES ($1, $2, $3::hazard_type, $4, $5::jsonb, $6, $7, $8, $9, $10, now(), $11, $12::jsonb)
    RETURNING id
"""


@dataclass(frozen=True, slots=True)
class Nuova:
    """Una misura da mettere in coda."""

    nome: str
    hazard: str | None
    comando: str
    parametri: dict[str, str]
    argomenti: list[str] = field(default_factory=list)
    issue: int | None = None
    descrizione: str = ""
    priorita: int = 0
    dipende_da: list[str] = field(default_factory=list)
    #: L'impronta al momento della messa in coda (#871, migrazione 119).
    fingerprint: str | None = None
    fingerprint_inputs: dict[str, Any] | None = None
    #: Una corsa periodica ha la stessa identità a ogni periodo: la dedup è per nome.
    periodica: bool = False


def _valori(n: Nuova) -> tuple[Any, ...]:
    return (
        n.nome,
        n.descrizione,
        n.hazard,
        n.comando,
        json.dumps(n.parametri),
        n.argomenti,
        n.issue,
        n.priorita,
        _identita(n),
        n.dipende_da,
        n.fingerprint,
        json.dumps(n.fingerprint_inputs) if n.fingerprint_inputs is not None else None,
    )


def _escape_like(testo: str) -> str:
    return testo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _identita(n: Nuova) -> str:
    return identita(n.comando, n.hazard, n.parametri, n.argomenti)


async def aggiungi(nuova: Nuova) -> int:
    async with acquire() as conn:
        return await inserisci(conn, nuova)


async def inserisci(conn: Any, nuova: Nuova) -> int:
    """La riga in coda, sulla connessione (e nella transazione) di chi chiama."""
    nuovo: int = await conn.fetchval(_INSERISCI, *_valori(nuova))
    return nuovo


async def accoda_se_nuove(nuove: list[Nuova]) -> int:
    """Mette in coda quelle che il registro non conosce, per nome o per identità.

    Il programma lo chiama a ogni avvio del container: una misura già in coda,
    corsa o fallita non torna in coda da sola, e rimetterla è una scelta. La
    stessa misura sotto un altro nome non è una misura nuova (#871). Il lock
    rende la cosa sicura se `limen lab program` gira nello stesso momento:
    due chiamate non inseriscono due volte la stessa misura.
    """
    fatte = 0
    async with acquire() as conn, conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext('limen-lab-programma'))")
        for n in nuove:
            if n.periodica:
                # Una corsa del periodo prima ancora in coda o in corso basta:
                # con il runner fermo non se ne accumula una per periodo.
                base = n.nome.rsplit(" · ", 1)[0]
                gia = await conn.fetchval(
                    "SELECT 1 FROM esperimenti WHERE nome = $1"
                    " OR (nome LIKE $2 ESCAPE '\\' AND stato IN ('in_coda', 'in_corso'))",
                    n.nome,
                    _escape_like(base) + " · %",
                )
            else:
                gia = await conn.fetchval(
                    "SELECT 1 FROM esperimenti WHERE nome = $1 OR identita = $2",
                    n.nome,
                    _identita(n),
                )
            if gia:
                continue
            await conn.fetchval(_INSERISCI, *_valori(n))
            fatte += 1
        # I prerequisiti e i parametri di una corsa ancora in coda seguono il
        # programma: una riga messa in coda prima li prende qui (#876, #871).
        # Una corsa partita o finita non cambia.
        for n in nuove:
            await conn.execute(
                "UPDATE esperimenti SET dipende_da = $2"
                " WHERE nome = $1 AND stato = 'in_coda' AND dipende_da <> $2",
                n.nome,
                n.dipende_da,
            )
            # Anche i parametri: una riga in coda con il glob di prima prende
            # l'ingresso esplicito dai prerequisiti (#871). Identità compresa.
            await conn.execute(
                "UPDATE esperimenti SET parametri = $2::jsonb, identita = $3"
                " WHERE nome = $1 AND stato = 'in_coda' AND parametri <> $2::jsonb",
                n.nome,
                json.dumps(n.parametri),
                _identita(n),
            )
    return fatte


async def lista(limite: int = 200, scarto: int = 0) -> list[Esperimento]:
    """Prima quelli in corso, poi la coda nell'ordine in cui partirà, poi i finiti."""
    async with acquire() as conn:
        righe = await conn.fetch(
            f"""
            SELECT {_COLONNE} FROM esperimenti
            ORDER BY CASE stato WHEN 'in_corso' THEN 0 WHEN 'in_coda' THEN 1 ELSE 2 END,
                     CASE WHEN stato = 'in_coda' THEN -priorita END,
                     CASE WHEN stato = 'in_coda' THEN creato_at END,
                     coalesce(finito_at, creato_at) DESC, id DESC
            LIMIT $1 OFFSET $2
            """,
            limite,
            scarto,
        )
    return [_da_riga(r) for r in righe]


async def dettaglio(esperimento_id: int) -> Esperimento | None:
    async with acquire() as conn:
        r = await conn.fetchrow(
            f"SELECT {_COLONNE}, report FROM esperimenti WHERE id = $1", esperimento_id
        )
    return _da_riga(r, report=True) if r is not None else None


async def coda() -> list[Esperimento]:
    """Le corse in coda, per lo scheduler (#876)."""
    async with acquire() as conn:
        righe = await conn.fetch(
            f"SELECT {_COLONNE} FROM esperimenti WHERE stato = 'in_coda' ORDER BY id"
        )
    return [_da_riga(r) for r in righe]


async def stati_dei_nomi(nomi: list[str]) -> list[tuple[str, str]]:
    """(nome, stato) di ogni riga con uno di quei nomi: i prerequisiti."""
    if not nomi:
        return []
    async with acquire() as conn:
        righe = await conn.fetch(
            "SELECT nome, stato FROM esperimenti WHERE nome = ANY($1::text[])", nomi
        )
    return [(r["nome"], r["stato"]) for r in righe]


async def durate_recenti(ore: float) -> dict[str | None, float]:
    """Secondi di calcolo per pericolo dei tentativi iniziati nelle ultime ``ore``.

    Un tentativo ancora aperto conta fino a adesso."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT e.hazard_type::text AS hazard,
                   sum(extract(epoch FROM coalesce(t.finito_at, now()) - t.iniziato_at)) AS s
            FROM esperimenti_tentativi t JOIN esperimenti e ON e.id = t.esperimento_id
            WHERE t.iniziato_at > now() - make_interval(secs => $1)
            GROUP BY 1
            """,
            ore * 3600.0,
        )
    return {r["hazard"]: float(r["s"] or 0.0) for r in righe}


async def median_hours_by_command(days: int) -> dict[str, float]:
    """La durata mediana, in ore, delle corse finite negli ultimi ``days`` giorni,
    per comando: la base della fine stimata delle prove (#1020)."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT comando,
                   percentile_cont(0.5) WITHIN GROUP (
                       ORDER BY extract(epoch FROM finito_at - iniziato_at)
                   ) / 3600.0 AS ore
            FROM esperimenti
            WHERE stato = 'finito' AND iniziato_at IS NOT NULL
              AND finito_at > now() - make_interval(days => $1)
            GROUP BY 1
            """,
            days,
        )
    return {r["comando"]: float(r["ore"]) for r in righe if r["ore"] is not None}


@dataclass(frozen=True, slots=True)
class Risultato:
    """Dove sono i file di una corsa finita: l'ultimo tentativo riuscito (#871)."""

    esperimento_id: int
    tentativo: int | None
    cartella: str | None


async def risultati_finiti(nomi: list[str]) -> dict[str, Risultato]:
    """Per ogni nome, la corsa finita più recente e il suo ultimo tentativo riuscito.

    Una corsa di prima della 108 non ha tentativi: ``tentativo`` e
    ``cartella`` sono ``None`` e i file stanno in ``<cartella del lab>/<id>``.
    """
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT DISTINCT ON (e.nome) e.nome, e.id, t.numero, t.cartella
            FROM esperimenti e
            LEFT JOIN esperimenti_tentativi t
              ON t.esperimento_id = e.id AND t.stato = 'finito'
            WHERE e.nome = ANY($1::text[]) AND e.stato = 'finito'
            ORDER BY e.nome, e.id DESC, t.numero DESC NULLS LAST
            """,
            nomi,
        )
    return {r["nome"]: Risultato(r["id"], r["numero"], r["cartella"]) for r in righe}


async def picchi_gb(identita_corsa: str | None) -> list[float]:
    """I picchi di memoria che contano per la prossima corsa della stessa misura (#876).

    Quello dell'ultimo tentativo riuscito (il codice cambia: un picco vecchio
    non dice niente del codice di oggi) e quelli dei tentativi persi dopo, che
    il battito ha registrato mentre giravano: una corsa che ha fatto cadere la
    VM non riparte col default.
    """
    if identita_corsa is None:
        return []
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            WITH t AS (
                SELECT t.*, (t.risorse->>'picco_gb')::float AS gb
                FROM esperimenti_tentativi t JOIN esperimenti e ON e.id = t.esperimento_id
                WHERE e.identita = $1
            ), ultimo_ok AS (
                SELECT max(iniziato_at) AS da FROM t WHERE stato = 'finito'
            )
            SELECT gb FROM t, ultimo_ok
            WHERE gb IS NOT NULL
              AND (iniziato_at = ultimo_ok.da
                   OR (errore = $2 AND (ultimo_ok.da IS NULL OR iniziato_at > ultimo_ok.da)))
            """,
            identita_corsa,
            _INTERROTTO,
        )
    return [float(r["gb"]) for r in righe]


async def picco_in_corso(esperimento_id: int, numero: int, picco_gb: float) -> None:
    """Il picco della corsa che gira, scritto dal battito: sopravvive a un crash."""
    async with acquire() as conn:
        await conn.execute(
            """
            UPDATE esperimenti_tentativi
            SET risorse = jsonb_build_object('picco_gb', $3::float)
            WHERE esperimento_id = $1 AND numero = $2 AND stato = 'in_corso'
            """,
            esperimento_id,
            numero,
            picco_gb,
        )


async def scegli(adesso: datetime | None = None) -> lab_scheduler.Choice:
    """La prossima corsa secondo ``config/lab_scheduler.yaml``, senza prenderla."""
    p = lab_scheduler.policy()
    in_coda = await coda()
    nomi = sorted({n for e in in_coda for n in e.dipende_da})
    stati = lab_scheduler.name_states(await stati_dei_nomi(nomi))
    return lab_scheduler.choose(
        [
            lab_scheduler.Candidate(
                id=e.id,
                name=e.nome,
                hazard=e.hazard_type,
                priority=e.priorita,
                queued_at=e.in_coda_da or e.creato_at,
                requires=e.dipende_da,
            )
            for e in in_coda
        ],
        states=stati,
        recent_seconds=await durate_recenti(p.fairness_window_hours),
        now=adesso or datetime.now(UTC),
        p=p,
    )


async def prendi_prossimo(runner: str, cartella: str) -> Esperimento | None:
    """La corsa che lo scheduler sceglie, già ``in_corso``; ``None`` se nessuna è pronta."""
    scelta = await scegli()
    if scelta.chosen is None:
        return None
    return await prendi(scelta.chosen.id, runner, cartella)


async def prendi(esperimento_id: int, runner: str, cartella: str) -> Esperimento | None:
    """La corsa scelta, già ``in_corso`` col suo tentativo nuovo; ``None`` se non è più in coda.

    Compare-and-swap su ``stato = 'in_coda'``: due runner non prendono la
    stessa riga, e una corsa annullata fra la scelta e la presa non parte. Il
    tentativo ha la cartella ``<cartella>/<id>/<numero>``: le corse precedenti
    restano.
    """
    async with acquire() as conn, conn.transaction():
        r = await conn.fetchrow(
            f"""
            UPDATE esperimenti
            SET stato = 'in_corso', iniziato_at = now(), avanzamento = NULL,
                tentativo = tentativo + 1, runner = $1, battito_at = now(),
                finito_at = NULL, errore = NULL
            WHERE id = $2 AND stato = 'in_coda'
            RETURNING {_COLONNE}
            """,
            runner,
            esperimento_id,
        )
        if r is None:
            return None
        await conn.execute(
            """
            INSERT INTO esperimenti_tentativi (esperimento_id, numero, runner, cartella)
            VALUES ($1, $2, $3, $4)
            """,
            r["id"],
            r["tentativo"],
            runner,
            f"{cartella.rstrip('/')}/{r['id']}/{r['tentativo']}",
        )
    return _da_riga(r)


async def battito(esperimento_id: int, runner: str) -> None:
    """Il runner è vivo e la corsa va avanti."""
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET battito_at = now() "
            "WHERE id = $1 AND stato = 'in_corso' AND runner = $2",
            esperimento_id,
            runner,
        )


async def avanza(esperimento_id: int, avanzamento: dict[str, Any]) -> None:
    async with acquire() as conn:
        await conn.execute(
            "UPDATE esperimenti SET avanzamento = $2::jsonb, battito_at = now() "
            "WHERE id = $1 AND stato = 'in_corso'",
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
    codice_uscita: int | None = None,
    risorse: dict[str, Any] | None = None,
    commit_sha: str | None = None,
) -> None:
    """Chiude la corsa e il suo tentativo, che da qui non cambia più."""
    m = json.dumps(metriche) if metriche is not None else None
    p = json.dumps(provenienza) if provenienza is not None else None
    async with acquire() as conn, conn.transaction():
        numero = await conn.fetchval(
            """
            UPDATE esperimenti
            SET stato = $2, finito_at = now(), metriche = $3::jsonb, report = $4,
                provenienza = $5::jsonb, errore = $6
            WHERE id = $1 AND stato = 'in_corso'
            RETURNING tentativo
            """,
            esperimento_id,
            stato,
            m,
            report,
            p,
            errore,
        )
        if numero is None:
            return
        await conn.execute(
            """
            UPDATE esperimenti_tentativi
            SET stato = $3, finito_at = now(), metriche = $4::jsonb, provenienza = $5::jsonb,
                errore = $6, codice_uscita = $7, risorse = $8::jsonb, commit_sha = $9
            WHERE esperimento_id = $1 AND numero = $2 AND stato = 'in_corso'
            """,
            esperimento_id,
            numero,
            # Il tentativo ha solo in_corso, finito e fallito: una corsa non
            # eseguita (annullata) ha un tentativo che non ha prodotto niente.
            "fallito" if stato == "annullato" else stato,
            m,
            p,
            errore,
            codice_uscita,
            json.dumps(risorse) if risorse is not None else None,
            commit_sha,
        )


_INTERROTTO = "interrotto: il laboratorio si è fermato durante la corsa"


async def interrotti(
    runner: str,
    lease_secondi: float,
    *,
    includi_propri: bool = True,
    max_ripresi: int = 0,
) -> tuple[int, int]:
    """Le corse ``in_corso`` che non finiranno più. Ritorna (perse, rimesse in coda).

    Sono quelle di questo runner (un riavvio rapido; ``includi_propri=False``
    quando il controllo gira durante una corsa propria) e quelle il cui
    battito è più vecchio di ``lease_secondi``. Una corsa di un altro runner
    vivo non si tocca. Il tentativo perso si chiude fallito; la corsa torna in
    coda se è stata persa meno di ``max_ripresi`` volte (#876), se no è fallita.
    """
    async with acquire() as conn, conn.transaction():
        persi = await conn.fetch(
            """
            SELECT id, tentativo, ripresi_auto FROM esperimenti
            WHERE stato = 'in_corso'
              AND ((runner IS NULL OR runner = $1) AND $3
                   OR battito_at IS NULL OR battito_at < now() - make_interval(secs => $2))
            FOR UPDATE
            """,
            runner,
            lease_secondi,
            includi_propri,
        )
        ripresi = 0
        for r in persi:
            await conn.execute(
                """
                UPDATE esperimenti_tentativi
                SET stato = 'fallito', finito_at = now(), errore = $3
                WHERE esperimento_id = $1 AND numero = $2 AND stato = 'in_corso'
                """,
                r["id"],
                r["tentativo"],
                _INTERROTTO,
            )
            if r["ripresi_auto"] < max_ripresi:
                await conn.execute(
                    "UPDATE esperimenti SET stato = 'in_coda', runner = NULL, avanzamento = NULL,"
                    " iniziato_at = NULL, in_coda_da = now(), ripresi_auto = ripresi_auto + 1,"
                    " errore = $2 WHERE id = $1",
                    r["id"],
                    f"{_INTERROTTO}: di nuovo in coda",
                )
                ripresi += 1
            else:
                await conn.execute(
                    "UPDATE esperimenti SET stato = 'fallito', finito_at = now(), errore = $2"
                    " WHERE id = $1",
                    r["id"],
                    _INTERROTTO,
                )
    return len(persi), ripresi


async def tentativi(esperimento_id: int) -> list[Tentativo]:
    """I tentativi di un esperimento, dal più recente."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT esperimento_id, numero, stato, runner, iniziato_at, finito_at, cartella,
                   commit_sha, codice_uscita, errore, metriche, provenienza, risorse
            FROM esperimenti_tentativi WHERE esperimento_id = $1 ORDER BY numero DESC
            """,
            esperimento_id,
        )
    return [
        Tentativo(
            esperimento_id=r["esperimento_id"],
            numero=r["numero"],
            stato=r["stato"],
            runner=r["runner"],
            iniziato_at=r["iniziato_at"],
            finito_at=r["finito_at"],
            cartella=r["cartella"],
            commit_sha=r["commit_sha"],
            codice_uscita=r["codice_uscita"],
            errore=r["errore"],
            metriche=_json(r["metriche"]),
            provenienza=_json(r["provenienza"]),
            risorse=_json(r["risorse"]),
        )
        for r in righe
    ]


async def set_attempt_fingerprint(
    esperimento_id: int, numero: int, fingerprint: str, document: dict[str, Any]
) -> None:
    """L'impronta con cui il tentativo è davvero partito (#871). Solo se aperto."""
    async with acquire() as conn:
        await conn.execute(
            """
            UPDATE esperimenti_tentativi SET fingerprint = $3, fingerprint_inputs = $4::jsonb
            WHERE esperimento_id = $1 AND numero = $2 AND stato = 'in_corso'
            """,
            esperimento_id,
            numero,
            fingerprint,
            json.dumps(document),
        )


async def runs_with_fingerprint(fingerprint: str) -> list[PastRun]:
    """Le corse con quell'impronta: i tentativi, e le righe in coda che non ne hanno."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT e.id, e.nome, t.stato, t.numero, e.decisione, e.decisione_nota
            FROM esperimenti_tentativi t JOIN esperimenti e ON e.id = t.esperimento_id
            WHERE t.fingerprint = $1
            UNION ALL
            SELECT e.id, e.nome, e.stato, NULL, e.decisione, e.decisione_nota
            FROM esperimenti e
            WHERE e.fingerprint = $1
              AND NOT EXISTS (SELECT 1 FROM esperimenti_tentativi t
                              WHERE t.esperimento_id = e.id AND t.fingerprint = $1)
            ORDER BY 1, 4 NULLS LAST
            """,
            fingerprint,
        )
    return [
        PastRun(
            experiment_id=r["id"],
            name=r["nome"],
            state=r["stato"],
            attempt=r["numero"],
            decision=r["decisione"],
            decision_note=r["decisione_nota"],
        )
        for r in righe
    ]


async def data_snapshot() -> dict[str, str]:
    """L'ultima versione di ogni ``(source, dataset)``: i dati come li vede una corsa."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT DISTINCT ON (source, dataset) source, dataset, version
            FROM dataset_versions
            ORDER BY source, dataset, fetched_at DESC, id DESC
            """
        )
    return {f"{r['source']}/{r['dataset']}": r["version"] for r in righe}


def _iso(v: datetime | None) -> str | None:
    return v.isoformat() if v is not None else None


def _tentativo_storia(t: Any) -> dict[str, Any]:
    return {
        "attempt": t["numero"],
        "state": t["stato"],
        "runner": t["runner"],
        "started_at": _iso(t["iniziato_at"]),
        "finished_at": _iso(t["finito_at"]),
        "commit": t["commit_sha"],
        "exit_code": t["codice_uscita"],
        "error": t["errore"],
        "metrics": _json(t["metriche"]),
        "resources": _json(t["risorse"]),
        "fingerprint": t["fingerprint"],
    }


def _esperimento_storia(r: Any, attempts: list[dict[str, Any]]) -> dict[str, Any]:
    e = _da_riga(r)
    return {
        "id": e.id,
        "name": e.nome,
        "description": e.descrizione,
        "issue": e.issue,
        "command": e.comando,
        "hazard": e.hazard_type,
        "parameters": e.parametri,
        "arguments": e.argomenti,
        "identity": e.identita,
        "fingerprint": r["fingerprint"],
        "state": e.stato,
        "created_at": _iso(e.creato_at),
        "finished_at": _iso(e.finito_at),
        "metrics": e.metriche,
        "error": e.errore,
        "decision": e.decisione,
        "decision_note": e.decisione_nota,
        "decided_at": _iso(e.decisione_at),
        "review": _json(r["review"]),
        "attempts": attempts,
    }


async def history(*, issue: int | None = None, key: str | None = None) -> list[dict[str, Any]]:
    """La memoria del laboratorio per un'issue o per un'impronta (#871).

    ``key`` è un prefisso esadecimale: trova le corse con quell'impronta (della
    messa in coda o di un tentativo) e quelle con quell'identità, cioè la
    stessa misura su un altro codice o su altri dati. Dal più recente; ogni
    esperimento con i suoi tentativi, le metriche misurate e la decisione.
    """
    if (issue is None) == (key is None):
        raise ValueError("serve un'issue o un'impronta, una delle due")
    async with acquire() as conn:
        if issue is not None:
            esperimenti = await conn.fetch(
                f"SELECT {_COLONNE}, fingerprint, review FROM esperimenti WHERE issue = $1 "
                "ORDER BY id DESC",
                issue,
            )
        else:
            esperimenti = await conn.fetch(
                f"""
                SELECT {_COLONNE}, fingerprint, review FROM esperimenti e
                WHERE e.fingerprint LIKE $1 OR e.identita LIKE $1
                   OR EXISTS (SELECT 1 FROM esperimenti_tentativi t
                              WHERE t.esperimento_id = e.id AND t.fingerprint LIKE $1)
                ORDER BY id DESC
                """,
                f"{(key or '').lower()}%",
            )
        tentativi = await conn.fetch(
            """
            SELECT esperimento_id, numero, stato, runner, iniziato_at, finito_at, commit_sha,
                   codice_uscita, errore, metriche, risorse, fingerprint
            FROM esperimenti_tentativi WHERE esperimento_id = ANY($1::bigint[])
            ORDER BY esperimento_id, numero DESC
            """,
            [r["id"] for r in esperimenti],
        )
    per_esperimento: dict[int, list[dict[str, Any]]] = {}
    for t in tentativi:
        per_esperimento.setdefault(t["esperimento_id"], []).append(_tentativo_storia(t))
    return [_esperimento_storia(r, per_esperimento.get(r["id"], [])) for r in esperimenti]


async def book_history() -> list[dict[str, Any]]:
    """Tutto il registro per il libro della ricerca (#881), dal più vecchio.

    La forma di :func:`history`, più il documento improntato (l'istantanea dei
    dati) e la provenienza del report, che il libro confronta con
    ``docs/misure``."""
    async with acquire() as conn:
        esperimenti = await conn.fetch(
            f"SELECT {_COLONNE}, fingerprint, fingerprint_inputs FROM esperimenti ORDER BY id"
        )
        tentativi = await conn.fetch(
            """
            SELECT esperimento_id, numero, stato, runner, iniziato_at, finito_at, commit_sha,
                   codice_uscita, errore, metriche, risorse, fingerprint
            FROM esperimenti_tentativi ORDER BY esperimento_id, numero DESC
            """
        )
    per_esperimento: dict[int, list[dict[str, Any]]] = {}
    for t in tentativi:
        per_esperimento.setdefault(t["esperimento_id"], []).append(_tentativo_storia(t))
    return [
        {
            **_esperimento_storia(r, per_esperimento.get(r["id"], [])),
            "fingerprint_inputs": _json(r["fingerprint_inputs"]),
            "provenance": _json(r["provenienza"]),
        }
        for r in esperimenti
    ]


async def completa_identita() -> int:
    """Scrive l'identità delle righe nate prima della migrazione 108. Idempotente."""
    async with acquire() as conn, conn.transaction():
        righe = await conn.fetch(
            "SELECT id, comando, hazard_type::text AS hazard_type, parametri, argomenti "
            "FROM esperimenti WHERE identita IS NULL FOR UPDATE"
        )
        for r in righe:
            await conn.execute(
                "UPDATE esperimenti SET identita = $2 WHERE id = $1",
                r["id"],
                identita(
                    r["comando"], r["hazard_type"], _json(r["parametri"]) or {}, r["argomenti"]
                ),
            )
    return len(righe)


async def annulla(esperimento_id: int) -> bool:
    """Solo dalla coda: una corsa partita si ferma fermando il container."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            "UPDATE esperimenti SET stato = 'annullato', finito_at = now() "
            "WHERE id = $1 AND stato = 'in_coda'",
            esperimento_id,
        )
    return esito.endswith(" 1")


async def riprova(esperimento_id: int) -> bool:
    """Rimette in coda una corsa fallita o annullata, con gli stessi parametri.

    Il programma non la riaccoda da solo: riconosce le corse per nome. I
    tentativi di prima restano in ``esperimenti_tentativi``, con il loro
    errore e le loro risorse; la prossima corsa è un tentativo nuovo."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            """
            UPDATE esperimenti
            SET stato = 'in_coda', iniziato_at = NULL, finito_at = NULL,
                avanzamento = NULL, errore = NULL, metriche = NULL, provenienza = NULL,
                review = NULL, in_coda_da = now(), ripresi_auto = 0
            WHERE id = $1 AND stato IN ('fallito', 'annullato')
            """,
            esperimento_id,
        )
    return esito.endswith(" 1")


async def review_material(experiment_id: int) -> Any | None:
    """Ciò che il revisore legge (#877): l'esperimento, l'ultimo tentativo, le esposizioni.

    Ritorna un :class:`limen.core.lab_review.Material`, o ``None`` se l'id non c'è.
    """
    from limen.core.lab_review import Exposure, Material

    async with acquire() as conn:
        r = await conn.fetchrow(
            f"SELECT {_COLONNE}, fingerprint, fingerprint_inputs FROM esperimenti WHERE id = $1",
            experiment_id,
        )
        if r is None:
            return None
        t = await conn.fetchrow(
            """
            SELECT numero, commit_sha, fingerprint, fingerprint_inputs
            FROM esperimenti_tentativi WHERE esperimento_id = $1
            ORDER BY numero DESC LIMIT 1
            """,
            experiment_id,
        )
        exposures = await conn.fetch(
            """
            SELECT attempt, holdout_id, final_attempt, starts_on, ends_on
            FROM lab_exposures WHERE experiment_id = $1 ORDER BY attempt, id
            """,
            experiment_id,
        )
    e = _da_riga(r)
    return Material(
        experiment_id=e.id,
        name=e.nome,
        command=e.comando,
        hazard=e.hazard_type,
        state=e.stato,
        parameters=e.parametri,
        arguments=tuple(e.argomenti),
        metrics=e.metriche,
        provenance=e.provenienza,
        fingerprint=r["fingerprint"],
        fingerprint_inputs=_json(r["fingerprint_inputs"]),
        attempt=t["numero"] if t else None,
        attempt_commit=t["commit_sha"] if t else None,
        attempt_fingerprint=t["fingerprint"] if t else None,
        attempt_fingerprint_inputs=_json(t["fingerprint_inputs"]) if t else None,
        exposures=tuple(
            Exposure(
                x["attempt"], x["holdout_id"], x["final_attempt"], x["starts_on"], x["ends_on"]
            )
            for x in exposures
        ),
        decision=e.decisione,
    )


async def experiment_by_fingerprint(prefix: str) -> int | None:
    """L'esperimento finito più recente con quell'impronta (messa in coda o tentativo)."""
    async with acquire() as conn:
        found: int | None = await conn.fetchval(
            """
            SELECT e.id FROM esperimenti e
            WHERE e.stato = 'finito'
              AND (e.fingerprint LIKE $1
                   OR EXISTS (SELECT 1 FROM esperimenti_tentativi t
                              WHERE t.esperimento_id = e.id AND t.fingerprint LIKE $1))
            ORDER BY e.id DESC LIMIT 1
            """,
            f"{prefix.lower()}%",
        )
    return found


async def save_review(experiment_id: int, review: dict[str, Any]) -> bool:
    """Scrive la revisione su un esperimento finito; la precedente si sostituisce."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            "UPDATE esperimenti SET review = $2::jsonb WHERE id = $1 AND stato = 'finito'",
            experiment_id,
            json.dumps(review, ensure_ascii=False),
        )
    return esito.endswith(" 1")


async def decidi(
    esperimento_id: int, decisione: str, nota: str, *, only_if_undecided: bool = False
) -> bool:
    """La decisione GO/NO-GO, solo su un esperimento finito.

    ``only_if_undecided``: solo se nessuno ha ancora deciso. Il decisore AI non
    sovrascrive mai la decisione di una persona."""
    async with acquire() as conn:
        esito: str = await conn.execute(
            """
            UPDATE esperimenti
            SET decisione = $2, decisione_nota = $3, decisione_at = now()
            WHERE id = $1 AND stato = 'finito' AND (NOT $4 OR decisione IS NULL)
            """,
            esperimento_id,
            decisione,
            nota,
            only_if_undecided,
        )
    return esito.endswith(" 1")


async def osservabilita(*, falliti_ore: float, limite: int) -> list[dict[str, Any]]:
    """Le corse in corso, in coda e fallite nelle ultime ``falliti_ore`` (#879).

    Ognuna con l'ultimo tentativo (risorse, impronta, inizio): la pagina
    ``#/laboratorio/stato`` ne fa la coda e la salute. Grezze: la forma è di
    :mod:`limen.core.lab_osservabilita`.
    """
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT e.id, e.nome, e.issue, e.hazard_type::text AS hazard_type, e.comando,
                   e.stato, e.priorita, e.tentativo, e.runner, e.creato_at, e.in_coda_da,
                   e.iniziato_at, e.finito_at, e.battito_at, e.avanzamento, e.errore,
                   e.dipende_da, e.fingerprint, e.identita,
                   t.numero AS t_numero, t.stato AS t_stato, t.risorse AS t_risorse,
                   t.fingerprint AS t_fingerprint, t.iniziato_at AS t_iniziato_at,
                   t.finito_at AS t_finito_at, t.codice_uscita AS t_codice_uscita
            FROM esperimenti e
            LEFT JOIN LATERAL (
                SELECT * FROM esperimenti_tentativi t
                WHERE t.esperimento_id = e.id ORDER BY t.numero DESC LIMIT 1
            ) t ON true
            WHERE e.stato IN ('in_corso', 'in_coda')
               OR (e.stato = 'fallito'
                   AND e.finito_at > now() - make_interval(secs => $1))
            ORDER BY CASE e.stato WHEN 'in_corso' THEN 0 WHEN 'in_coda' THEN 1 ELSE 2 END,
                     CASE WHEN e.stato = 'in_coda' THEN -e.priorita END,
                     coalesce(e.in_coda_da, e.creato_at), e.finito_at DESC NULLS LAST, e.id
            LIMIT $2
            """,
            falliti_ore * 3600.0,
            limite,
        )
    out: list[dict[str, Any]] = []
    for r in righe:
        d = dict(r)
        d["avanzamento"] = _json(d["avanzamento"])
        d["t_risorse"] = _json(d["t_risorse"])
        d["dipende_da"] = list(d["dipende_da"] or ())
        out.append(d)
    return out


async def attivita() -> dict[str, Any]:
    """Gli ultimi segni di vita del laboratorio e i conti della coda (#879).

    Il container non ha un battito suo: vivo vuol dire che una corsa batte,
    parte o finisce. Una coda vuota e ferma non è un guasto."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            """
            SELECT
                (SELECT max(battito_at) FROM esperimenti) AS ultimo_battito,
                (SELECT max(iniziato_at) FROM esperimenti_tentativi) AS ultimo_inizio,
                (SELECT max(finito_at) FROM esperimenti_tentativi) AS ultima_fine,
                (SELECT count(*) FROM esperimenti WHERE stato = 'in_corso') AS in_corso,
                (SELECT count(*) FROM esperimenti WHERE stato = 'in_coda') AS in_coda,
                (SELECT count(*) FROM esperimenti_tentativi
                 WHERE stato = 'fallito' AND finito_at > now() - interval '24 hours')
                    AS falliti_24h
            """
        )
    return dict(r)


async def timeline(giorni: int, limite: int = 300) -> list[dict[str, Any]]:
    """Le corse che toccano gli ultimi ``giorni``: create, partite o finite lì dentro.

    Per la striscia della dashboard ``#/lab``: senza report né metriche."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT id, nome, issue, hazard_type::text AS hazard_type, comando, stato,
                   creato_at, iniziato_at, finito_at
            FROM esperimenti
            WHERE coalesce(finito_at, now()) >= now() - make_interval(days => $1)
            ORDER BY coalesce(iniziato_at, creato_at) DESC, id DESC
            LIMIT $2
            """,
            giorni,
            limite,
        )
    return [dict(r) for r in righe]


async def latest_by_names(
    nomi: list[str], *, solo_finite: bool = False
) -> dict[str, dict[str, Any]]:
    """L'ultima corsa di ogni nome del programma, anche periodica (``nome · periodo``).

    Per i controlli programmati della dashboard (#891): nome, stato, fine,
    l'esito scritto nelle metriche (``outcome``) e la decisione GO/NO-GO.
    ``solo_finite``: l'ultima finita, anche se la seguente è già in coda."""
    async with acquire() as conn:
        righe = await conn.fetch(
            """
            SELECT DISTINCT ON (b.base)
                   b.base, e.id, e.nome, e.stato, e.creato_at, e.finito_at, e.decisione,
                   e.metriche ->> 'outcome' AS outcome
            FROM unnest($1::text[]) AS b(base)
            JOIN esperimenti e
              ON (e.nome = b.base OR starts_with(e.nome, b.base || ' · '))
             AND (NOT $2 OR e.stato = 'finito')
            ORDER BY b.base, e.creato_at DESC, e.id DESC
            """,
            nomi,
            solo_finite,
        )
    return {str(r["base"]): dict(r) for r in righe}


async def finished_by_commands(comandi: list[str], limite: int = 1000) -> list[Esperimento]:
    """Le corse finite di questi comandi, dalla più recente (obiettivi del laboratorio).

    Anche le righe con il vecchio nome italiano del comando: le legge
    ``_da_riga`` con il nome inglese."""
    from limen.core.command_names import COMMANDS

    nomi = sorted({*comandi, *(v for v, n in COMMANDS.items() if n in comandi)})
    async with acquire() as conn:
        righe = await conn.fetch(
            f"""
            SELECT {_COLONNE} FROM esperimenti
            WHERE stato = 'finito' AND comando = ANY($1::text[])
            ORDER BY finito_at DESC NULLS LAST, id DESC
            LIMIT $2
            """,
            nomi,
            limite,
        )
    return [_da_riga(r) for r in righe]


async def conti() -> dict[str, int]:
    """Quante corse in tutto e quante create nel mese UTC in corso."""
    async with acquire() as conn:
        r = await conn.fetchrow(
            """
            SELECT count(*) AS totale,
                   count(*) FILTER (
                       WHERE creato_at >= date_trunc('month', now() AT TIME ZONE 'UTC')
                                          AT TIME ZONE 'UTC') AS mese
            FROM esperimenti
            """
        )
    return {"total": int(r["totale"]), "month": int(r["mese"])}


__all__ = [
    "DECISIONI",
    "STATI",
    "Esperimento",
    "Nuova",
    "Tentativo",
    "accoda_se_nuove",
    "aggiungi",
    "annulla",
    "attivita",
    "avanza",
    "battito",
    "book_history",
    "chiudi",
    "coda",
    "completa_identita",
    "conti",
    "data_snapshot",
    "decidi",
    "dettaglio",
    "durate_recenti",
    "experiment_by_fingerprint",
    "finished_by_commands",
    "history",
    "inserisci",
    "interrotti",
    "latest_by_names",
    "lista",
    "median_hours_by_command",
    "osservabilita",
    "picchi_gb",
    "picco_in_corso",
    "prendi",
    "prendi_prossimo",
    "review_material",
    "riprova",
    "runs_with_fingerprint",
    "save_review",
    "scegli",
    "set_attempt_fingerprint",
    "stati_dei_nomi",
    "tentativi",
    "timeline",
]
