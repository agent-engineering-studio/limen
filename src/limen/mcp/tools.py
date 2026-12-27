"""``limen-ops`` MCP tool bodies — plain async functions, no MCP SDK here.

Read tools are thin queries over the operational tables (same SQL shapes as
the public API endpoints). The one mutating tool (``run_monitor``) is gated
by ``MCP_ADMIN_TOKEN``: env var unset ⇒ disabled (fail-closed).

Everything here is advisory/operator tooling: nothing participates in the
hourly scoring critical path, and nothing can alter a persisted score.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from limen.config.catalogo_dati import carica_catalogo
from limen.core.dati_di_base import completezza
from limen.core.logging import get_logger
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import segnali_da_factors
from limen.data.db import acquire
from limen.data.repos import dati_di_base_repo, forecast_checks_repo

if TYPE_CHECKING:
    from limen.core.satellite_analysis import Analisi
    from limen.data.object_store import ObjectStore

log = get_logger(__name__)

ADMIN_TOKEN_ENV = "MCP_ADMIN_TOKEN"

_LEVELS = ("None", "Low", "Moderate", "High", "VeryHigh")


class AdminAuthError(Exception):
    """Raised when a mutating tool is called without a valid admin token."""


def check_admin_token(token: str | None) -> None:
    """Fail-closed gate: env unset ⇒ always denied."""
    expected = os.environ.get(ADMIN_TOKEN_ENV, "").strip()
    if not expected:
        raise AdminAuthError(
            f"mutating tools are disabled: {ADMIN_TOKEN_ENV} is not set on the server"
        )
    if not token or not hmac.compare_digest(token.encode(), expected.encode()):
        raise AdminAuthError("invalid admin token")


def _coerce_hazard(value: str | None) -> HazardType:
    """Parse an agent-supplied hazard name.

    A tool boundary faces the outside, so validating here is right: an
    unknown name must say what is valid rather than silently score
    landslides and report them as something else.
    """
    if value is None:
        return DEFAULT_HAZARD
    try:
        return HazardType(value)
    except ValueError:
        known = ", ".join(h.value for h in HazardType)
        raise ValueError(f"unknown hazard {value!r}; known: {known}") from None


def _coerce_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            out = json.loads(value)
            return out if isinstance(out, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


async def risk_summary(
    aoi_id: str | None = None, hazard: str | None = None
) -> list[dict[str, Any]]:
    """Latest assessment summary per AOI: when, cells per level, max score."""
    # mv_latest_risk (latest assessment per cell, tile pipeline) — the raw
    # risk_assessments table grows by millions of rows/day nationally and
    # latest-per-AOI scans over it time out.
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT aoi_id, MAX(computed_at) AS computed_at,
                   COUNT(*) AS cells,
                   MAX(risk_score) FILTER (WHERE measured IS NOT FALSE) AS max_score,
                   COUNT(*) FILTER (WHERE risk_level IN ('High','VeryHigh')
                                      AND measured IS NOT FALSE) AS high_or_above,
                   COUNT(*) FILTER (WHERE risk_level = 'Moderate'
                                      AND measured IS NOT FALSE) AS moderate,
                   COUNT(*) FILTER (WHERE measured IS FALSE) AS not_measured
            FROM mv_latest_risk
            WHERE risk_score IS NOT NULL
              AND hazard_type = $2
              AND ($1::text IS NULL OR aoi_id = $1)
            GROUP BY aoi_id
            ORDER BY high_or_above DESC, max_score DESC NULLS LAST, aoi_id
            """,
            aoi_id,
            _coerce_hazard(hazard).value,
        )
    return [_summary_row(r) for r in rows]


def _summary_row(r: Any) -> dict[str, Any]:
    return {
        "aoi_id": str(r["aoi_id"]),
        "computed_at": r["computed_at"].isoformat(),
        "cells_scored": int(r["cells"]),
        # `None`: nessuna cella misurata, che non è un massimo di zero.
        "max_score": round(float(r["max_score"]), 3) if r["max_score"] is not None else None,
        "high_or_above": int(r["high_or_above"]),
        "moderate": int(r["moderate"]),
        "not_measured": int(r["not_measured"]),
    }


async def risk_summaries() -> dict[str, list[dict[str, Any]]]:
    """`risk_summary` di ogni pericolo abilitato, in una scansione sola.

    Il report nazionale la chiedeva una volta per il pericolo in testa e una
    per ogni blocco: quattro letture complete di `latest_risk` (1,4 GB con il
    `factors`, 3-5 s l'una). Stesse righe e stesso ordine, per pericolo.
    """
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT hazard_type::text AS hazard, aoi_id, MAX(computed_at) AS computed_at,
                   COUNT(*) AS cells,
                   MAX(risk_score) FILTER (WHERE measured IS NOT FALSE) AS max_score,
                   COUNT(*) FILTER (WHERE risk_level IN ('High','VeryHigh')
                                      AND measured IS NOT FALSE) AS high_or_above,
                   COUNT(*) FILTER (WHERE risk_level = 'Moderate'
                                      AND measured IS NOT FALSE) AS moderate,
                   COUNT(*) FILTER (WHERE measured IS FALSE) AS not_measured
            FROM mv_latest_risk
            WHERE risk_score IS NOT NULL
            GROUP BY hazard_type, aoi_id
            ORDER BY hazard_type, high_or_above DESC, max_score DESC NULLS LAST, aoi_id
            """
        )
    out: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(str(r["hazard"]), []).append(_summary_row(r))
    return out


async def top_risk_cells(
    limit: int = 10, aoi_id: str | None = None, hazard: str | None = None
) -> list[dict[str, Any]]:
    """Highest-scoring cells from each AOI's latest assessment (national ranking)."""
    limit = max(1, min(int(limit), 100))
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            -- Le stesse righe di `mv_latest_risk` con un punteggio (celle
            -- della griglia, pericoli abilitati), lette da `latest_risk`: la
            -- vista ordina su `g.id` e il planner ordinava tutto il pericolo
            -- (2-3 s), mentre qui l'ordine è quello dell'indice
            -- `latest_risk_hazard_score_idx` (migrazione 138).
            SELECT r.cell_id, g.aoi_id, r.score, r.class, r.computed_at
            FROM latest_risk r
            JOIN grid_cells g ON g.id = r.cell_id
            JOIN hazards h ON h.hazard = r.hazard_type AND h.enabled
            WHERE r.score IS NOT NULL
              AND r.measured IS NOT FALSE
              AND r.hazard_type = $3
              AND ($2::text IS NULL OR g.aoi_id = $2)
            -- cell_id spareggia: senza di esso una griglia con molte celle
            -- allo stesso punteggio (lo scenario normale in un giorno
            -- tranquillo) restituisce N righe arbitrarie, e un agente che
            -- ripete la domanda ottiene una risposta diversa senza motivo.
            ORDER BY r.score DESC, r.cell_id
            LIMIT $1
            """,
            limit,
            aoi_id,
            _coerce_hazard(hazard).value,
        )
    return [
        {
            "cell_id": str(r["cell_id"]),
            "aoi_id": str(r["aoi_id"]),
            "score": round(float(r["score"]), 3),
            "level": str(r["class"]),
            "computed_at": r["computed_at"].isoformat(),
        }
        for r in rows
    ]


async def cell_breakdown(cell_id: str, hazard: str | None = None) -> dict[str, Any]:
    """Latest persisted per-component breakdown + briefing for one cell."""
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT cell_id, computed_at, score, class, factors, explanation
            FROM risk_assessments
            WHERE cell_id = $1 AND hazard_type = $2
            ORDER BY computed_at DESC
            LIMIT 1
            """,
            cell_id,
            _coerce_hazard(hazard).value,
        )
    if row is None:
        return {"error": f"no assessment for cell {cell_id!r}"}
    pericolo = _coerce_hazard(hazard)
    dati = await dati_di_base_repo.leggi(carica_catalogo(), cell_id, pericolo)
    factors = _coerce_json(row["factors"])
    return {
        "cell_id": str(row["cell_id"]),
        "computed_at": row["computed_at"].isoformat(),
        "score": round(float(row["score"]), 3),
        "level": str(row["class"]),
        "factors": factors,
        "explanation": _coerce_json(row["explanation"]),
        "dati_di_base": [d.model_dump(mode="json") for d in dati],
        "completezza": completezza(dati, segnali_da_factors(pericolo, factors)).model_dump(),
    }


async def recent_alerts(
    threshold: str = "Moderate",
    since_hours: int = 24,
    limit: int = 50,
    hazard: str | None = None,
) -> list[dict[str, Any]]:
    """Cells at/above ``threshold`` in the last ``since_hours`` hours."""
    if threshold not in _LEVELS:
        threshold = "Moderate"
    levels = list(_LEVELS[_LEVELS.index(threshold) :])
    since_hours = max(1, min(int(since_hours), 24 * 30))
    limit = max(1, min(int(limit), 500))
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT ra.cell_id, g.aoi_id, ra.score, ra.class, ra.computed_at
            FROM risk_assessments ra
            JOIN grid_cells g ON g.id = ra.cell_id
            WHERE ra.class = ANY($1::text[])
              AND ra.hazard_type = $4
              AND ra.computed_at >= now() - ($2::int * interval '1 hour')
            ORDER BY ra.computed_at DESC, ra.score DESC
            LIMIT $3
            """,
            levels,
            since_hours,
            limit,
            _coerce_hazard(hazard).value,
        )
    return [
        {
            "cell_id": str(r["cell_id"]),
            "aoi_id": str(r["aoi_id"]),
            "score": round(float(r["score"]), 3),
            "level": str(r["class"]),
            "computed_at": r["computed_at"].isoformat(),
        }
        for r in rows
    ]


async def _senza_meteo() -> dict[str, Any] | None:
    from limen.integrations.openmeteo.client import RIMEDIO_INDIRIZZO, istanza_senza_indirizzo

    if (nome := await istanza_senza_indirizzo()) is None:
        return None
    log.error("mcp.meteo_senza_indirizzo", nome=nome)
    return {"error": f"il servizio meteo «{nome}» non ha un indirizzo: {RIMEDIO_INDIRIZZO}"}


async def run_monitor(
    aoi_id: str,
    admin_token: str | None = None,
    cell_limit: int | None = None,
    hazard: str | None = None,
) -> dict[str, Any]:
    """Run the full MAF workflow once for ``aoi_id`` (admin only).

    ``hazard`` selects which danger to score. An unscorable one raises at
    build time with a message naming what is missing.
    """
    check_admin_token(admin_token)
    from limen.agents.workflows.main_workflow import build_hazard_workflow
    from limen.core.models.context import MonitoringContext

    if errore := await _senza_meteo():
        return errore
    hz = _coerce_hazard(hazard)
    workflow = build_hazard_workflow(hz, cell_limit=cell_limit)
    ctx = MonitoringContext(aoi_id=aoi_id, hazard_type=hz, valuation_time=datetime.now(UTC))
    result = await workflow.run(ctx)
    out = result.context
    log.info(
        "mcp.run_monitor.done",
        aoi_id=aoi_id,
        hazard=hz.value,
        cells=len(out.cell_results),
    )
    return {
        "aoi_id": aoi_id,
        "hazard": hz.value,
        "assessment_id": out.assessment_id,
        "cells_scored": len(out.cell_results),
        "high_or_above": out.assessment.cells_high_or_above if out.assessment else 0,
        "dispatched_alerts": list(out.dispatched_alerts),
    }


async def build_static_report(admin_token: str | None = None) -> dict[str, Any]:
    """Generate the static HTML risk report once (idempotent). Admin only.

    Wraps ``limen report build``: the recurring generation is already handled
    by Limen's APScheduler (JOB_DAILY_REPORT / JOB_HTML_REPORT); this tool lets
    an agent trigger an on-demand build. Returns the archive path, or a skip
    when the assessment signature is unchanged.
    """
    check_admin_token(admin_token)
    from limen.config.settings import get_settings
    from limen.integrations._http import SharedHttpClient
    from limen.report.builder import build_report as _build

    try:
        result = await _build(get_settings())
    finally:
        await SharedHttpClient.aclose()
    log.info("mcp.build_report.done", build=str(result) if result is not None else "skipped")
    return {"build": str(result) if result is not None else None, "skipped": result is None}


async def run_forecast_history(
    admin_token: str | None = None,
    aoi_ids: list[str] | None = None,
    hazard: str | None = None,
) -> dict[str, Any]:
    """Persist the per-cell forecast trend (+24/48/72h, ≥Moderate). Admin only.

    Wraps ``limen forecast-history`` so the sidebar / report trend can be
    refreshed on demand. ``aoi_ids`` omitted ⇒ every seeded AOI.
    """
    check_admin_token(admin_token)
    from limen.agents.workflows.forecast_history import (
        run_forecast_history as _run,
    )

    if errore := await _senza_meteo():
        return errore
    hz = _coerce_hazard(hazard)
    total = await _run(aoi_ids=aoi_ids, hazard=hz)
    log.info("mcp.forecast_history.done", cells=total, hazard=hz.value, aois=aoi_ids or "all")
    return {"cells_persisted": total, "aoi_ids": aoi_ids, "hazard": hz.value}


async def checks_status() -> dict[str, Any]:
    """I controlli sulle previsioni, la stessa lettura di ``limen checks`` (#1048)."""
    return await forecast_checks_repo.statuses()


async def cycle_status() -> dict[str, Any]:
    """I dati sono pronti da pubblicare? Lo stato di ``limen cycle --stato`` e i lavori avviati."""
    from limen.cli.cycle import leggi_stato
    from limen.config.settings import get_settings
    from limen.core.ciclo import carica_limiti
    from limen.mcp import lavori

    stato = await leggi_stato(get_settings(), carica_limiti())
    return {**stato.come_json(), "lavori": lavori.stato()}


async def cycle_start(admin_token: str | None = None) -> dict[str, Any]:
    """Porta punteggi e previsione in pari, in sottofondo. Admin only."""
    check_admin_token(admin_token)
    from limen.mcp import lavori

    return await lavori.avvia("cycle")


async def satellite_images_start(
    istat_code: str, hazard: str, when: str, admin_token: str | None = None
) -> dict[str, Any]:
    """Chiede foto Sentinel e acqua vista da GFM attorno a un evento, in sottofondo. Admin only."""
    check_admin_token(admin_token)
    from limen.cli.satellite_images import RichiestaNonValidaError, interpreta
    from limen.core.satellite_images import id_serie
    from limen.mcp import lavori

    try:
        pericolo, evento = interpreta(istat_code, hazard, when, datetime.now(UTC))
    except RichiestaNonValidaError as exc:
        return {"error": str(exc)}
    esito = await lavori.avvia_limen(
        "satellite_images", ["satellite-images", istat_code, pericolo.value, evento.isoformat()]
    )
    return (
        esito if "error" in esito else {**esito, "set_id": id_serie(evento, istat_code, pericolo)}
    )


async def satellite_images_status(set_id: str | None = None) -> dict[str, Any]:
    """Le serie di foto salvate e il lavoro in corso; nessun percorso della macchina."""
    from limen.config.settings import get_settings
    from limen.data import satellite_images as archivio
    from limen.data.object_store import build_object_store
    from limen.mcp import lavori

    lavoro = lavori.stato().get("satellite_images")
    try:
        serie = await archivio.elenca(build_object_store(get_settings().object_store))
    except (OSError, ValueError) as exc:
        log.warning("integration.degraded", source="satellite_images", error=str(exc))
        return {"available": False, "sets": [], "job": lavoro}
    scelte = [s for s in serie if set_id is None or s.id == set_id][:20]
    return {
        "available": True,
        "sets": [s.model_dump(mode="json") for s in scelte],
        "job": lavoro,
        "note": (
            "Una foto assente ha il suo motivo: non vuol dire che non sia successo niente. "
            "water.flood_km2 è un minimo, vale solo per observable_pct dell'area e non è "
            "un'allerta. water con status not_observable, no_pass, not_yet o failed vuol dire "
            "che non si sa, e water null che non è stata cercata: mai «nessun allagamento»."
        ),
    }


async def satellite_start(
    istat_code: str, hazard: str, when: str, admin_token: str | None = None
) -> dict[str, Any]:
    """Chiede al servizio satellitare che cosa si vede dopo un evento. Admin only."""
    check_admin_token(admin_token)
    from limen.cli.satellite_images import RichiestaNonValidaError, interpreta
    from limen.config.settings import get_settings
    from limen.core import satellite_analysis as analisi
    from limen.data import satellite_analyses as archivio
    from limen.data.db import acquire
    from limen.data.object_store import build_object_store
    from limen.integrations import satellite_service as servizio
    from limen.integrations.copernicus import cdse_budget

    adesso = datetime.now(UTC)
    try:
        pericolo, evento = interpreta(istat_code, hazard, when, adesso)
    except RichiestaNonValidaError as exc:
        return {"error": str(exc)}
    if pericolo not in analisi.PERICOLI:
        return {"error": "per le frane non c'è un modello misurato: usa satellite_images_start"}
    async with acquire() as conn:
        riga = await conn.fetchrow(
            "SELECT name, ST_XMin(geom) AS o, ST_YMin(geom) AS s, ST_XMax(geom) AS e, "
            "ST_YMax(geom) AS n FROM comuni WHERE istat_code = $1",
            istat_code,
        )
    if riga is None:
        return {"error": f"comune sconosciuto: {istat_code}"}
    nuova = analisi.Analisi(
        id=analisi.id_analisi(evento, istat_code, pericolo),
        istat_code=istat_code,
        name=riga["name"],
        hazard=pericolo,
        event_at=evento,
        started_at=adesso,
        bounds=(riga["o"], riga["s"], riga["e"], riga["n"]),
    )
    store = build_object_store(get_settings().object_store)
    try:
        gia = next((a for a in await archivio.elenca(store) if a.id == nuova.id), None)
        if gia is not None:
            # Finita e mai letta, o ancora in corso: rifarla la pagherebbe due volte.
            esito = gia.result or await servizio.esito(gia.id)
            if esito is None:
                return {"analysis_id": gia.id, "running": True, "note": "già in corso"}
            if esito.outcome == "observed":
                await archivio.salva(store, gia.model_copy(update={"result": esito}))
                return {"analysis_id": gia.id, "running": False, "note": "già fatta: leggi l'esito"}
        if manca := await servizio.impedimento(nuova):
            return {"analysis_id": nuova.id, "outcome": "not_run", "reason": manca}
        unita = await servizio.costo(nuova)
        await cdse_budget.prenota(unita, nuova.id, adesso, cdse_budget.ANALISI)
        # Prima dell'avvio: un'analisi partita senza scheda non la troverebbe più nessuno.
        await archivio.salva(store, nuova)
    except servizio.ServizioSpentoError:
        return {"analysis_id": nuova.id, "outcome": "not_run", "reason": "service_off"}
    except (servizio.RifiutataError, cdse_budget.OltreTettoError) as exc:
        return {"error": str(exc)}
    try:
        await servizio.avvia(nuova, unita)
    except (servizio.ServizioSpentoError, servizio.RifiutataError) as exc:
        return {
            "analysis_id": nuova.id,
            "error": f"avvio non confermato ({exc}): controlla con satellite_status",
            "units_reserved": unita,
        }
    _segui(store, nuova)
    return {"analysis_id": nuova.id, "running": True, "units_reserved": unita}


#: Le analisi che questo server sta seguendo: senza un riferimento asyncio può perderle.
_seguite: set[asyncio.Task[None]] = set()
_ATTESA_S = 15.0
_GIRI = 80  # venti minuti: oltre i quindici che il servizio concede


def _segui(store: ObjectStore, analisi: Analisi) -> None:
    """Salva l'esito appena c'è, così resta leggibile anche a servizio spento."""
    from limen.data import satellite_analyses as archivio
    from limen.integrations import satellite_service as servizio

    async def segui() -> None:
        for _ in range(_GIRI):
            await asyncio.sleep(_ATTESA_S)
            try:
                esito = await servizio.esito(analisi.id)
            except servizio.ServizioSpentoError:
                continue
            if esito is not None:
                await archivio.salva(store, analisi.model_copy(update={"result": esito}))
                return

    compito = asyncio.create_task(segui())
    _seguite.add(compito)
    compito.add_done_callback(_seguite.discard)


async def satellite_status(analysis_id: str | None = None) -> dict[str, Any]:
    """Le analisi satellitari chieste e il loro esito; nessun percorso della macchina."""
    from limen.config.settings import get_settings
    from limen.core import satellite_analysis as analisi
    from limen.data import satellite_analyses as archivio
    from limen.data.object_store import build_object_store
    from limen.integrations import satellite_service as servizio

    store = build_object_store(get_settings().object_store)
    try:
        salvate = await archivio.elenca(store)
    except OSError as exc:
        log.warning("integration.degraded", source="satellite_analysis", error=str(exc))
        return {"available": False, "analyses": []}
    fuori, spento = [], False
    for a in [x for x in salvate if analysis_id in (None, x.id)][:20]:
        esito, in_corso = a.result, False
        if esito is None and not spento:
            try:
                esito = await servizio.esito(a.id)
                in_corso = esito is None
            except servizio.ServizioSpentoError:
                spento = True
        if esito is None and spento:
            # Riacceso, il servizio può ancora avere l'esito.
            esito = analisi.non_eseguita("service_off")
        fuori.append(
            {
                **a.model_dump(mode="json", exclude={"result"}),
                "running": in_corso,
                "result": None if esito is None else esito.model_dump(mode="json"),
            }
        )
    return {
        "available": True,
        "analyses": fuori,
        "note": (
            "outcome observed: event_km2 è una stima del modello su visible_pct dell'area; "
            "riporta anche caution e credit. not_observed e not_run vogliono dire che non si sa, "
            "con il motivo in reason: mai «nessun danno». Zero km² non prova che non sia successo "
            "niente. Non è un'allerta e non cambia nessun punteggio."
        ),
    }


async def export(admin_token: str | None = None) -> dict[str, Any]:
    """Fotografa i dati per il sito statico e controlla la fotografia. Admin only.

    Non pubblica: la pubblicazione resta allo script, con il ``gh`` dell'utente.
    """
    check_admin_token(admin_token)
    from limen.mcp import lavori

    return await lavori.avvia("export")


async def text_context(aoi_id: str | None = None, hazard: str | None = None) -> dict[str, Any]:
    """Cosa serve per raccontare una regione; senza ``aoi_id``, quali regioni raccontare."""
    from limen.agents import testi_regione

    if aoi_id is None:
        return {"da_scrivere": await testi_regione.elenco()}
    hz = _coerce_hazard(hazard)
    return await testi_regione.contesto(aoi_id, hz) or {
        "error": f"no {hz.value} assessment for AOI {aoi_id!r}"
    }


async def text_save(
    admin_token: str | None,
    aoi_id: str,
    hazard: str,
    livello: str,
    testo: str,
    testo_en: str = "",
    modello: str = "claude",
) -> dict[str, Any]:
    """Salva il testo di una regione se supera i controlli dei numeri. Admin only."""
    check_admin_token(admin_token)
    from limen.agents import testi_regione

    try:
        await testi_regione.salva(
            aoi_id,
            _coerce_hazard(hazard),
            livello=livello,
            testo=testo,
            testo_en=testo_en,
            modello=modello,
        )
    except testi_regione.TestoRifiutatoError as exc:
        return {"salvato": False, "motivi": exc.motivi}
    return {"salvato": True, "inglese": bool(testo_en.strip())}


async def case_list(hazard: str | None = None, days: int = 30, limit: int = 20) -> dict[str, Any]:
    """Gli eventi verificati accanto alla previsione di Limen e al bollettino del giorno prima."""
    from datetime import timedelta

    from limen.core import casi_evento

    oggi = datetime.now(UTC).date()
    return await casi_evento.elenco(
        None if hazard is None else _coerce_hazard(hazard),
        oggi - timedelta(days=max(1, min(days, 365))),
        max(1, min(limit, 50)),
    )


async def case_check(istat_codes: str, hazard: str, when: str) -> dict[str, Any]:
    """Lo stesso confronto per un evento non ancora registrato. Non scrive."""
    from limen.core import casi_evento

    quando = datetime.fromisoformat(when)
    if quando.tzinfo is None:
        return {"error": "l'ora dell'evento vuole il fuso: 2026-10-10T15:00+02:00"}
    comuni = [c.strip() for c in istat_codes.split(",") if c.strip()]
    if not comuni:
        return {"error": "serve almeno un codice ISTAT"}
    return await casi_evento.caso(_coerce_hazard(hazard), quando, comuni)


async def event_record(
    admin_token: str | None,
    slug: str,
    hazard: str,
    event: dict[str, Any],
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Registra un evento verificato; misura ed esito li calcola Limen. Admin only."""
    check_admin_token(admin_token)
    from limen.cli.registra_verifica import EventoRifiutatoError, registra_evento

    try:
        return await registra_evento(slug=slug, pericolo=hazard, evento=event, fonti=sources)
    except EventoRifiutatoError as exc:
        return {"registrato": False, "motivo": str(exc)}


async def bulletin_archive(
    admin_token: str | None, from_day: str | None = None, to_day: str | None = None
) -> dict[str, Any]:
    """Porta in archivio i bollettini DPC passati, una volta sola ciascuno. Admin only."""
    check_admin_token(admin_token)
    from datetime import date

    from limen.cli.dpc_bollettini import importa_archivio

    return await importa_archivio(
        date.fromisoformat(from_day) if from_day else None,
        date.fromisoformat(to_day) if to_day else None,
    )


async def ems_attivazioni() -> dict[str, Any]:
    """Le attivazioni alluvionali Copernicus EMS nel catalogo di Limen (#713).

    Acqua **osservata dopo** l'evento da satellite: un limite inferiore, non
    un'allerta né una previsione. Cita l'`attribuzione` di ogni attivazione.
    """
    from limen.core import ems_registro

    return {"avvertenza": ems_registro.AVVERTENZA, "attivazioni": await ems_registro.attivazioni()}


async def ems_registro_comuni(codice: str) -> dict[str, Any]:
    """I comuni ISTAT toccati dall'acqua osservata di un'attivazione EMS (#713).

    Per comune: km² d'acqua (unione dei prodotti non di monitoraggio), inizio
    dell'evento, date osservate e prodotti. La prima richiesta su
    un'attivazione grande può costare un minuto. Cita l'`attribuzione` e
    l'`avvertenza`: acqua vista dal satellite, non un'allerta.
    """
    from limen.core import ems_registro

    codice = codice.strip().upper()
    righe = await ems_registro.registro(codice)
    if righe is None:
        return {"attivazione": codice, "error": "attivazione non in catalogo"}
    return ems_registro.registro_json(codice, righe)


async def comune_risk(istat_code: str) -> dict[str, Any]:
    """Rollup di un comune su **tutti** i pericoli, per un codice ISTAT.

    Non più a pericolo unico (migrazione 051): la riga porta i tre pericoli
    affiancati in `hazards`, e `worst_class` resta il peggiore fra essi —
    la stessa chiave di prima, con un significato più largo.

    `affidabilita_iffi` dice quanto fidarsi dell'inventario IFFI in quel
    comune (#669): riportane la `lettura` quando parli delle frane censite.
    Poche frane in un comune poco rilevato non vogliono dire terreno sicuro.
    """
    from limen.data.repos.comune_risk import comune_detail

    detail = await comune_detail(istat_code)
    return detail["comune"] if detail else {"error": f"comune {istat_code!r} not found"}


async def top_comuni(limit: int = 10, aoi_id: str | None = None) -> list[dict[str, Any]]:
    """Comuni da Moderato in su, dal peggiore fra tutti i pericoli (nazionale o per AOI)."""
    from limen.data.repos.comune_risk import top_comuni as _top

    return await _top(aoi_id=aoi_id, limit=limit)


async def hazards() -> dict[str, Any]:
    """Hazards this deployment can score, with their Italian labels."""
    from limen.data.repos.hazards_repo import scorable_with_labels

    return {
        "items": [
            {"hazard": h.value, "label_it": label} for h, label in await scorable_with_labels()
        ],
        "default": DEFAULT_HAZARD.value,
    }


async def national_report(hazard: str | None = None) -> dict[str, Any]:
    """Aggregate national picture: regions, top cells, ML shadow, 24h alerts.

    One hazard leads — ``hazard`` picks it, the default leads when omitted —
    and the payload keeps the shape it had when landslide was the only one, so
    a client that predates the hazard dimension reads it unchanged. Two
    sections are added on top (#58): ``hazards``, one block per hazard this
    deployment can score, and ``cascades``, the cross-hazard rules currently
    firing. Both are additive: nothing that existed moved.
    """
    hz = _coerce_hazard(hazard)
    summaries = await risk_summaries()
    regions = summaries.get(hz.value, [])
    top = await top_risk_cells(limit=10, hazard=hz.value)
    async with acquire() as conn:
        ml_rows = await conn.fetch(
            """
            WITH latest AS (
                SELECT aoi_id, MAX(computed_at) AS ts
                FROM model_runs WHERE hazard_type = $1 GROUP BY aoi_id
            )
            SELECT m.cell_id, m.aoi_id, m.probability, m.risk_class
            FROM model_runs m
            JOIN latest l ON l.aoi_id = m.aoi_id AND l.ts = m.computed_at
            WHERE m.hazard_type = $1
            ORDER BY m.probability DESC
            LIMIT 10
            """,
            hz.value,
        )
        alerts_24h = await conn.fetchval(
            """SELECT COUNT(*) FROM alert_dispatches
               WHERE dispatched_at >= now() - interval '24 hours'
                 AND hazard_type = $1""",
            hz.value,
        )
        forecast_24h = await conn.fetchval(
            """SELECT COUNT(*) FROM forecast_dispatches
               WHERE dispatched_at >= now() - interval '24 hours'
                 AND hazard_type = $1 AND istat_code IS NULL""",
            hz.value,
        )
    from limen.integrations.geoserver_source.comuni import comuni_for_points

    async def _places(cell_ids: list[str]) -> list[str | None]:
        if not cell_ids:
            return []
        async with acquire() as conn:
            pts = await conn.fetch(
                """
                SELECT id, ST_X(ST_Centroid(geom)) AS lon,
                       ST_Y(ST_Centroid(geom)) AS lat
                FROM grid_cells WHERE id = ANY($1::text[])
                """,
                cell_ids,
            )
        by_id = {str(r["id"]): (float(r["lon"]), float(r["lat"])) for r in pts}
        ordered = [by_id.get(c, (0.0, 0.0)) for c in cell_ids]
        return await comuni_for_points(ordered)

    top_places = await _places([c["cell_id"] for c in top])
    for c, place in zip(top, top_places, strict=True):
        c["place"] = place
    ml_cells = [str(r["cell_id"]) for r in ml_rows]
    ml_places = await _places(ml_cells)

    per_hazard = await _per_hazard_blocks(_places, summaries)
    cascades = await active_cascades()

    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "hazard": hz.value,
        "regions": regions,
        "totals": {
            "regions": len(regions),
            "cells": sum(r["cells_scored"] for r in regions),
            "high_or_above": sum(r["high_or_above"] for r in regions),
            "moderate": sum(r["moderate"] for r in regions),
            "not_measured": sum(r["not_measured"] for r in regions),
        },
        "top_cells": top,
        "ml_top_cells": [
            {
                "cell_id": str(r["cell_id"]),
                "aoi_id": str(r["aoi_id"]),
                "probability": round(float(r["probability"]), 3),
                "level": str(r["risk_class"]),
                "place": place,
            }
            for r, place in zip(ml_rows, ml_places, strict=True)
        ],
        "alerts_24h": int(alerts_24h or 0),
        "forecast_alerts_24h": int(forecast_24h or 0),
        "hazards": per_hazard,
        "cascades": cascades,
    }
    report["report_it"] = render_national_report_it(report)
    report["report_en"] = render_national_report_en(report)
    return report


async def _per_hazard_blocks(
    places: Callable[[list[str]], Awaitable[list[str | None]]],
    summaries: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """One summary block per scorable hazard, for the report's hazard sections.

    ``places`` is threaded in rather than called here so the whole report
    resolves comune names in one batch: the lookup goes to GeoServer, and one
    call per hazard would triple that traffic for a page that already has the
    points in hand.
    """
    from limen.data.repos.hazards_repo import scorable_with_labels

    labelled = await scorable_with_labels()
    blocks: list[dict[str, Any]] = []
    for hazard, label in labelled:
        summary = summaries.get(hazard.value, [])
        top = await top_risk_cells(limit=5, hazard=hazard.value)
        blocks.append(
            {
                "hazard": hazard.value,
                "label_it": label,
                "regions": summary,
                "totals": {
                    "regions": len(summary),
                    "cells": sum(r["cells_scored"] for r in summary),
                    "high_or_above": sum(r["high_or_above"] for r in summary),
                    "moderate": sum(r["moderate"] for r in summary),
                    "not_measured": sum(r["not_measured"] for r in summary),
                },
                # L'età del dato **per pericolo**, che finora non esisteva da
                # nessuna parte: la pagina mostrava un solo «aggiornato» per
                # tutta la sezione, e con l'alluvione ferma da due giorni
                # accanto all'incendio di un'ora fa diceva una cosa falsa su
                # una delle due. Non costa una query: `risk_summary` porta
                # già il `computed_at` di ogni regione.
                "computed_at": max((r["computed_at"] for r in summary), default=None),
                "top_cells": top,
            }
        )

    flat = [c["cell_id"] for b in blocks for c in b["top_cells"]]
    names = await places(flat)
    it = iter(names)
    for b in blocks:
        for c in b["top_cells"]:
            c["place"] = next(it)
    return blocks


async def active_cascades() -> dict[str, Any]:
    """Cross-hazard rules currently firing, read from persisted scores (#58).

    Not recomputed: the post-fire multiplier is a field of the flood
    breakdown, so the report says what the engine actually applied rather than
    what it would apply now. A disabled rule reports nothing at all — the
    section must not imply a cascade is watching when ``cascades.yaml`` turned
    it off.
    """
    from limen.core.cascades import load_cascades

    rules = load_cascades()
    out: dict[str, Any] = {}

    if rules.post_fire_flood.enabled:
        async with acquire() as conn:
            row = await conn.fetchrow(
                """
                SELECT count(*) AS cells,
                       max((factors->>'post_fire_multiplier')::float) AS max_multiplier,
                       min((factors->>'months_since_fire')::float) AS min_months
                FROM latest_risk
                WHERE hazard_type = 'flood'
                  -- `latest_risk` e non `risk_assessments` (#125): «l'ultimo
                  -- passaggio» è esattamente ciò che questa tabella tiene,
                  -- una riga per cella invece delle ~19 milioni al giorno
                  -- dello storico. Misurato prima del cambio: questa query
                  -- da sola faceva scadere il report nazionale, perché
                  -- estraeva due campi JSON da ogni riga dell'ultimo giorno.
                  -- La finestra resta: uno stato fermo da più di un giorno
                  -- non descrive una cascata attiva.
                  AND computed_at >= now() - interval '24 hours'
                  AND (factors->>'post_fire_multiplier')::float > 1.0
                """
            )
        out["post_fire_flood"] = {
            "window_months": rules.post_fire_flood.window_months,
            "cells": int(row["cells"] or 0) if row else 0,
            "max_multiplier": (
                round(float(row["max_multiplier"]), 3)
                if row and row["max_multiplier"] is not None
                else None
            ),
            "months_since_fire_min": (
                round(float(row["min_months"]), 1)
                if row and row["min_months"] is not None
                else None
            ),
        }

    if rules.joint_rain.enabled:
        # La soglia della regola, non quella della vista: `v_multi_hazard`
        # pubblica due livelli precotti (Moderate+ e High+) e `min_level` può
        # essere qualunque classe, quindi il conteggio si fa sui livelli
        # espansi dalla scala — esatto per ogni valore configurato.
        at_or_above = list(_LEVELS[_LEVELS.index(rules.joint_rain.min_level.value) :])
        async with acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT cell_id, aoi_id,
                       max(risk_score) AS worst_score,
                       array_agg(hazard_type::text ORDER BY hazard_type::text) AS hazards
                FROM mv_latest_risk
                WHERE risk_level::text = ANY($1::text[])
                GROUP BY cell_id, aoi_id
                HAVING count(*) >= 2
                ORDER BY max(risk_score) DESC NULLS LAST, cell_id
                LIMIT 10
                """,
                at_or_above,
            )
            total = await conn.fetchval(
                """
                SELECT count(*) FROM (
                    SELECT cell_id FROM mv_latest_risk
                    WHERE risk_level::text = ANY($1::text[])
                    GROUP BY cell_id HAVING count(*) >= 2
                ) j
                """,
                at_or_above,
            )
        out["joint_rain"] = {
            "min_level": rules.joint_rain.min_level.value,
            "window_hours": rules.joint_rain.window_hours,
            "cells": int(total or 0),
            "top_cells": [
                {
                    "cell_id": str(r["cell_id"]),
                    "aoi_id": str(r["aoi_id"]),
                    "score": round(float(r["worst_score"]), 3),
                    "hazards": list(r["hazards"] or []),
                }
                for r in rows
            ],
        }

    return out


async def multi_hazard_summary(
    cell_id: str | None = None, aoi_id: str | None = None
) -> dict[str, Any]:
    """Quadro di una cella o di un'AOI su tutti i pericoli valutati (#58).

    The one tool that answers "what is threatening this place", as opposed to
    "how bad is this hazard here" — every other read tool takes a hazard and
    reports on that one alone, which makes the cross-hazard question N calls
    and a client-side join.
    """
    if not cell_id and not aoi_id:
        raise ValueError("serve cell_id oppure aoi_id")

    async with acquire() as conn:
        if cell_id:
            rows = await conn.fetch(
                """
                SELECT hazard_type, risk_score, risk_level, computed_at,
                       risk_score IS NOT NULL AND COALESCE(measured, true) AS measured
                FROM mv_latest_risk
                WHERE cell_id = $1
                ORDER BY hazard_type
                """,
                cell_id,
            )
            worst = await conn.fetchrow(
                """
                SELECT aoi_id, worst_hazard, worst_level, worst_score,
                       hazards_at_moderate, hazards_at_high
                FROM v_multi_hazard WHERE cell_id = $1
                """,
                cell_id,
            )
            if worst is None:
                raise ValueError(f"cella sconosciuta: {cell_id!r}")
            return {
                "scope": "cell",
                "cell_id": cell_id,
                "aoi_id": str(worst["aoi_id"]),
                "worst_hazard": (
                    str(worst["worst_hazard"]) if worst["worst_level"] is not None else None
                ),
                "worst_level": (
                    str(worst["worst_level"]) if worst["worst_level"] is not None else None
                ),
                "hazards_at_moderate": list(worst["hazards_at_moderate"] or []),
                "hazards_at_high": list(worst["hazards_at_high"] or []),
                "per_hazard": [
                    {
                        "hazard": str(r["hazard_type"]),
                        "score": (
                            round(float(r["risk_score"]), 3)
                            if r["risk_score"] is not None
                            else None
                        ),
                        "level": str(r["risk_level"]) if r["risk_level"] is not None else None,
                        "computed_at": (r["computed_at"].isoformat() if r["computed_at"] else None),
                        # Uno zero non misurato non è «nessun pericolo».
                        "measured": bool(r["measured"]),
                    }
                    for r in rows
                ],
            }

        agg = await conn.fetch(
            """
            SELECT hazard_type,
                   count(*) FILTER (WHERE risk_score IS NOT NULL) AS cells_scored,
                   max(risk_score) FILTER (WHERE measured IS NOT FALSE) AS max_score,
                   count(*) FILTER (WHERE risk_level IN ('High','VeryHigh')
                                      AND measured IS NOT FALSE) AS high_or_above,
                   count(*) FILTER (WHERE risk_level = 'Moderate'
                                      AND measured IS NOT FALSE) AS moderate,
                   count(*) FILTER (WHERE measured IS FALSE) AS not_measured,
                   max(computed_at) AS computed_at
            FROM mv_latest_risk
            WHERE aoi_id = $1
            GROUP BY hazard_type
            ORDER BY hazard_type
            """,
            aoi_id,
        )
        joint = await conn.fetchval(
            """SELECT count(*) FROM v_multi_hazard
               WHERE aoi_id = $1 AND array_length(hazards_at_high, 1) >= 2""",
            aoi_id,
        )
    if not agg:
        raise ValueError(f"AOI sconosciuta o senza valutazioni: {aoi_id!r}")
    return {
        "scope": "aoi",
        "aoi_id": aoi_id,
        "cells_multi_hazard_high": int(joint or 0),
        "per_hazard": [
            {
                "hazard": str(r["hazard_type"]),
                "cells_scored": int(r["cells_scored"] or 0),
                "max_score": (
                    round(float(r["max_score"]), 3) if r["max_score"] is not None else None
                ),
                "high_or_above": int(r["high_or_above"] or 0),
                "moderate": int(r["moderate"] or 0),
                "not_measured": int(r["not_measured"] or 0),
                "computed_at": r["computed_at"].isoformat() if r["computed_at"] else None,
            }
            for r in agg
        ],
    }


def _niente_di_misurato(totals: dict[str, Any]) -> bool:
    """Nessuna cella misurata: gli zeri dei totali non dicono niente."""
    return 0 < int(totals["cells"]) <= int(totals.get("not_measured") or 0)


def _render_hazard_sections_it(report: dict[str, Any]) -> list[str]:
    """Una riga per pericolo. Solo numeri già nel report, come il resto."""
    blocks = report.get("hazards") or []
    # Con un solo pericolo valutato le sezioni ripeterebbero il paragrafo
    # principale parola per parola.
    if len(blocks) < 2:
        return []
    lines = ["", "Per tipo di pericolo:"]
    for b in blocks:
        t = b["totals"]
        label = str(b["label_it"]).lower()
        if t["cells"] == 0:
            lines.append(f"· {label}: nessuna valutazione disponibile.")
            continue
        pezzi = []
        if t["high_or_above"]:
            pezzi.append(f"{t['high_or_above']} zone a rischio alto")
        if t["moderate"]:
            pezzi.append(f"{t['moderate']} moderate")
        if not pezzi and _niente_di_misurato(t):
            lines.append(f"· {label}: dati non misurati, non si può dire se ci sia pericolo.")
            continue
        stato = ", ".join(pezzi) if pezzi else "nessuna zona sopra il livello basso"
        if t.get("not_measured"):
            stato += f", {t['not_measured']} senza dati"
        riga = f"· {label}: {stato}"
        top = b["top_cells"][0] if b["top_cells"] else None
        # Il punto peggiore si nomina solo se merita attenzione: a rischio
        # basso sarebbe il massimo di una lista tranquilla, e leggerlo
        # accanto a un nome di paese lo fa sembrare un avviso.
        if top and top["level"] in ("High", "VeryHigh"):
            dove = top.get("place") or "una zona non abitata"
            riga += f" — il punto peggiore è {dove} ({top['score']:.2f})"
        lines.append(riga + ".")
    return lines


def _render_cascade_section_it(report: dict[str, Any]) -> list[str]:
    """Sezione cascate: cosa un pericolo sta facendo a un altro, in italiano."""
    casc = report.get("cascades") or {}
    lines: list[str] = []

    pff = casc.get("post_fire_flood")
    if pff and pff["cells"]:
        lines.append(
            f"Effetto post-incendio: {pff['cells']} aree bruciate negli ultimi "
            f"{pff['window_months']:.0f} mesi hanno il terreno che assorbe meno, "
            f"quindi il rischio di allagamento è più alto del normale "
            f"(fino a {pff['max_multiplier']:.1f} volte)."
        )

    jr = casc.get("joint_rain")
    if jr and jr["cells"]:
        top = jr["top_cells"][0] if jr["top_cells"] else None
        riga = (
            f"Rischio combinato: {jr['cells']} aree sono sopra la soglia per "
            f"più di un pericolo contemporaneamente"
        )
        if top:
            quali = " e ".join(top["hazards"])
            riga += f" (la più critica: {quali})"
        lines.append(riga + ".")

    return ["", *lines] if lines else []


_NOMI_EN = {"landslide": "landslide", "flood": "flood", "wildfire": "wildfire"}


def render_national_report_en(report: dict[str, Any]) -> str:
    """Lo stesso rendering in inglese, per il sito nella seconda lingua.

    Riga per riga quello italiano: stessi numeri, stesso ordine. I nomi dei
    luoghi restano italiani.
    """
    t = report["totals"]
    dt = datetime.fromisoformat(report["generated_at"])
    lines = [f"Update of {dt:%d/%m/%Y} at {dt:%H:%M} UTC.", ""]

    if t["high_or_above"] > 0:
        hot = [r for r in report["regions"] if r["high_or_above"] > 0]
        where = ", ".join(
            f"{r['aoi_id'].removeprefix('it-').replace('-', ' ').title()} ({r['high_or_above']})"
            for r in hot[:5]
        )
        lines.append(f"⚠ {t['high_or_above']} areas at HIGH or very high risk: {where}.")
    elif _niente_di_misurato(t):
        lines.append("Data not measured: areas at high risk cannot be assessed right now.")
    else:
        lines.append("No area of Italy is at high risk right now.")

    regions = "1 region" if t["regions"] == 1 else f"{t['regions']} regions"
    lines.append(
        f"{t['moderate']:,} areas of 1 km² show a moderate risk, "
        f"out of {t['cells']:,} monitored in {regions}."
    )

    if report["top_cells"]:
        c = report["top_cells"][0]
        where = c.get("place") or "an uninhabited area"
        region = c["aoi_id"].removeprefix("it-").replace("-", " ").title()
        lines.append(
            f"The place to watch is {where}, in {region} (score {c['score']:.2f} out of 1)."
        )

    if report["ml_top_cells"]:
        m = report["ml_top_cells"][0]
        where = m.get("place") or "an uninhabited area"
        lines.append(
            f"The experimental machine-learning model — under observation, it issues no "
            f"warnings — points to {where} as the highest probability ({m['probability']:.0%})."
        )

    blocks = report.get("hazards") or []
    if len(blocks) >= 2:
        lines.extend(["", "By hazard:"])
        for b in blocks:
            bt = b["totals"]
            label = _NOMI_EN.get(str(b.get("hazard")), str(b["label_it"]).lower())
            if bt["cells"] == 0:
                lines.append(f"· {label}: no assessment available.")
                continue
            parts = []
            if bt["high_or_above"]:
                parts.append(f"{bt['high_or_above']} areas at high risk")
            if bt["moderate"]:
                parts.append(f"{bt['moderate']} moderate")
            if not parts and _niente_di_misurato(bt):
                lines.append(f"· {label}: data not measured, hazard cannot be assessed.")
                continue
            row = f"· {label}: {', '.join(parts) if parts else 'no area above the low level'}"
            if bt.get("not_measured"):
                row += f", {bt['not_measured']} without data"
            top = b["top_cells"][0] if b["top_cells"] else None
            if top and top["level"] in ("High", "VeryHigh"):
                where = top.get("place") or "an uninhabited area"
                row += f" — the worst spot is {where} ({top['score']:.2f})"
            lines.append(row + ".")

    casc = report.get("cascades") or {}
    extra: list[str] = []
    pff = casc.get("post_fire_flood")
    if pff and pff["cells"]:
        extra.append(
            f"Post-fire effect: {pff['cells']} areas burnt in the last "
            f"{pff['window_months']:.0f} months have ground that absorbs less, so the "
            f"flood risk is higher than normal (up to {pff['max_multiplier']:.1f} times)."
        )
    jr = casc.get("joint_rain")
    if jr and jr["cells"]:
        top = jr["top_cells"][0] if jr["top_cells"] else None
        row = (
            f"Combined risk: {jr['cells']} areas are above threshold "
            f"for more than one hazard at once"
        )
        if top:
            row += f" (the most critical: {' and '.join(top['hazards'])})"
        extra.append(row + ".")
    if extra:
        lines.extend(["", *extra])

    lines.append("")
    prev = report["forecast_alerts_24h"]
    prev_txt = (
        "no issue forecast at 48 hours" if prev == 0 else f"{prev} forecast reports at 48 hours"
    )
    lines.append(
        f"In the last 24 hours: {report['alerts_24h']} reports above threshold "
        f"(sent only if a channel is on), {prev_txt}."
    )
    return "\n".join(lines)


def render_national_report_it(report: dict[str, Any]) -> str:
    """Rendering italiano per non esperti — righe brevi, un fatto per riga.

    Deterministico: solo numeri presenti nel report. Il frontend lo
    mostra con ``white-space: pre-line``, i canali testuali (Telegram,
    webhook) beneficiano delle stesse interruzioni di riga.
    """
    t = report["totals"]
    dt = datetime.fromisoformat(report["generated_at"])
    lines = [f"Aggiornamento del {dt:%d/%m/%Y} alle {dt:%H:%M} UTC.", ""]

    if t["high_or_above"] > 0:
        hot = [r for r in report["regions"] if r["high_or_above"] > 0]
        dove = ", ".join(
            f"{r['aoi_id'].removeprefix('it-').replace('-', ' ').title()} ({r['high_or_above']})"
            for r in hot[:5]
        )
        lines.append(f"⚠ {t['high_or_above']} zone a rischio ALTO o molto alto: {dove}.")
    elif _niente_di_misurato(t):
        lines.append("Dati non misurati: non si può dire se ci siano zone a rischio alto.")
    else:
        lines.append("Nessuna zona d'Italia è a rischio alto in questo momento.")

    def _it(n: int) -> str:
        return f"{n:,}".replace(",", ".")

    regioni = "1 regione" if t["regions"] == 1 else f"{t['regions']} regioni"
    lines.append(
        f"{_it(t['moderate'])} aree da 1 km² mostrano un rischio moderato, "
        f"su {_it(t['cells'])} monitorate in {regioni}."
    )

    if report["top_cells"]:
        c = report["top_cells"][0]
        dove = c.get("place") or "una zona non abitata"
        regione = c["aoi_id"].removeprefix("it-").replace("-", " ").title()
        lines.append(
            f"Il punto da tenere d'occhio è {dove}, in {regione} (punteggio {c['score']:.2f} su 1)."
        )

    if report["ml_top_cells"]:
        m = report["ml_top_cells"][0]
        dove = m.get("place") or "una zona non abitata"
        lines.append(
            f"Il modello sperimentale di intelligenza artificiale — in fase di "
            f"osservazione, non genera allerte — indica {dove} come probabilità "
            f"più alta ({m['probability']:.0%})."
        )

    lines.extend(_render_hazard_sections_it(report))
    lines.extend(_render_cascade_section_it(report))

    lines.append("")
    prev = report["forecast_alerts_24h"]
    prev_txt = (
        "nessuna criticità prevista a 48 ore"
        if prev == 0
        else f"{prev} segnalazioni previste a 48 ore"
    )
    lines.append(
        f"Nelle ultime 24 ore: {report['alerts_24h']} segnalazioni sopra soglia "
        f"(inviate solo se un canale è acceso), {prev_txt}."
    )
    return "\n".join(lines)


# ── Radar DPC (#643): i fatti di dpc-radar, ognuno con il suo fotogramma ─────


async def radar_rain_at(lon: float, lat: float, hours: int = 1) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("rain_at", lambda f: f.rain_at(lon, lat, hours))


async def radar_area_summary(
    west: float, south: float, east: float, north: float, hours: int = 1
) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("area_summary", lambda f: f.area_summary(west, south, east, north, hours))


async def radar_storm_now(
    west: float | None = None,
    south: float | None = None,
    east: float | None = None,
    north: float | None = None,
) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("storm_now", lambda f: f.storm_now(west, south, east, north))


async def radar_rain_ahead(
    lon: float, lat: float, minutes: int = 60, mm: float = 20.0
) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("rain_ahead", lambda f: f.rain_ahead(lon, lat, minutes, mm))


async def radar_official_alert(
    lon: float | None = None, lat: float | None = None, place: str | None = None
) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("official_alert", lambda f: f.official_alert(lon, lat, place))


async def radar_status(lon: float | None = None, lat: float | None = None) -> dict[str, Any]:
    from limen.integrations.dpc.fatti import chiedi

    return await chiedi("radar_status", lambda f: f.radar_status(lon, lat))


def radar_rarity(lon: float, lat: float, hours: int, mm: float) -> dict[str, Any]:
    """Pura: la climatologia sta nel pacchetto, nessuna richiesta."""
    from dpc_radar import DpcRadarError

    from limen.integrations.dpc.fatti import fatti

    try:
        return fatti().rarity(lon, lat, hours, mm)
    except (DpcRadarError, ValueError) as exc:
        log.warning("integration.degraded", source="dpc_radar_facts", error=str(exc))
        return {}


def _istante(valore: str | None) -> datetime | None:
    if not valore:
        return None
    t = datetime.fromisoformat(valore)
    return t if t.tzinfo else t.replace(tzinfo=UTC)


async def landslide_zone_rain(
    cell_id: str | None = None,
    istat_code: str | None = None,
    hours: int = 72,
    until: str | None = None,
) -> dict[str, Any]:
    """Rain measured by the regional gauges near a landslide zone, against the trigger threshold.

    Archived nightly (ARPA Lombardia, Meteotrentino): ``until`` defaults to now,
    but the last hours may not be in the archive yet — use the radar tools for those.
    """
    from limen.config.settings import get_settings
    from limen.core.pioggia_frane import pioggia_zona_franosa

    return await pioggia_zona_franosa(
        cell_id=cell_id,
        istat_code=istat_code,
        ore=max(1, min(hours, 24 * 30)),
        fino_a=_istante(until),
        raggio_km=get_settings().pluviometri.raggio_km,
    )


async def rain_before_landslides(
    cell_id: str | None = None,
    istat_code: str | None = None,
    since: str = "2009-01-01",
    until: str | None = None,
    hours_before: int = 72,
) -> dict[str, Any]:
    """The dated landslides of a zone and the gauge rain in the hours before each."""
    from limen.config.settings import get_settings
    from limen.core.pioggia_frane import pioggia_prima_delle_frane

    dal = _istante(since)
    if dal is None:
        return {"error": "since must be an ISO date"}
    return await pioggia_prima_delle_frane(
        cell_id=cell_id,
        istat_code=istat_code,
        dal=dal,
        al=_istante(until),
        ore_prima=max(1, min(hours_before, 24 * 30)),
        raggio_km=get_settings().pluviometri.raggio_km,
    )
