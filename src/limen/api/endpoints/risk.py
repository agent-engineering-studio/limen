"""Risk lookup endpoints — latest AOI assessment + per-cell breakdown."""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import asdict
from datetime import timedelta
from functools import cache
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status

from limen.agents.chat_agents.briefing import deterministic_briefing
from limen.agents.chat_agents.prompts_registry import has_narrative
from limen.api.dependencies import CacheDep, DepsDep
from limen.api.jobs.ids import JOB_HOURLY_MONITORING
from limen.api.schemas import (
    AffidabilitaOut,
    CellBreakdownResponse,
    LatestAssessmentResponse,
    PienaOut,
    RadarOut,
)
from limen.config.catalogo_dati import carica_catalogo, catalogo_per
from limen.config.settings import ScoringEngineKind
from limen.core.cell_explain import contributions
from limen.core.dati_di_base import completezza
from limen.core.models.context import RiskAnalysisDTO
from limen.core.models.hazard import DEFAULT_HAZARD, HazardType
from limen.core.models.risk import (
    RiskLevel,
    segnali_da_factors,
)
from limen.core.piena import lettura as lettura_piena
from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds
from limen.core.scoring.reliability import radar_coverage, reliability_from_factors
from limen.core.scoring.resolver import challenger_kind, champion_kind
from limen.core.scoring.wildfire.climatology import percentile
from limen.core.weather_intelligence import SweepWeatherRun, sweep_weather
from limen.data.db import acquire
from limen.data.repos import (
    cell_forecast_repo,
    dati_di_base_repo,
    forecast_runs_repo,
    fwi_climatology_repo,
    glofas_repo,
    job_runs_repo,
    spiegazioni_repo,
)
from limen.data.repos.assessment_repo import record_from_row
from limen.integrations.dpc.cella import radar_per_cella
from limen.integrations.openmeteo.previous_runs import NODI_CORRETTORE, SPREAD_MODELS
from limen.integrations.openmeteo.previous_runs import NOMI as NOMI_MODELLI
from limen.integrations.openmeteo.profile import operational_model
from limen.integrations.openmeteo.redundancy import exclude_stalled

router = APIRouter(tags=["risk"])


def _coerce_json(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    return dict(json.loads(value))


@router.get("/api/aoi/{aoi_id}/risk/latest", response_model=LatestAssessmentResponse)
async def latest_assessment(
    aoi_id: str,
    deps: DepsDep,  # noqa: ARG001 — DI presence
    hazard: HazardType = DEFAULT_HAZARD,
) -> LatestAssessmentResponse:
    """Return the latest persisted assessment (one row per cell) for ``aoi_id``.

    ``hazard`` is validated by FastAPI against the enum, so an unknown value
    is a 422 and needs no hand-written check.
    """
    # `latest_risk` e non `risk_assessments` (#125). Cercare il massimo
    # `computed_at` nello storico significava attraversare le partizioni di
    # una regione: **misurati 103 secondi** per la sola Basilicata, contro un
    # timeout di comando di 180 — l'endpoint che alimenta la barra laterale
    # della dashboard era a un passo dal non rispondere più.
    #
    # Cambia una sfumatura, in meglio: prima si prendevano le righe di **un**
    # istante, quello dell'ultimo sweep, e una cella non rivalutata in quel
    # giro spariva dal conteggio. Ora si prende l'ultimo stato noto di ogni
    # cella, che è quello che la mappa disegna: le due superfici smettono di
    # poter dire numeri diversi.
    async with acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT lr.cell_id, lr.hazard_type, lr.computed_at, lr.horizon,
                   lr.score, lr.class, lr.factors, lr.explanation,
                   lr.pipeline_version
            FROM latest_risk lr
            JOIN grid_cells g ON g.id = lr.cell_id
            WHERE g.aoi_id = $1 AND lr.hazard_type = $2
            ORDER BY lr.score DESC
            """,
            aoi_id,
            hazard.value,
        )

    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no {hazard.value} assessment for AOI {aoi_id!r}",
        )

    records = [record_from_row(r) for r in rows]
    by_level = Counter(r.level.value for r in records)
    high_or_above = sum(1 for r in records if r.level in {RiskLevel.High, RiskLevel.VeryHigh})

    # La spiegazione è per regione, in una tabella sua (migrazione 064): lo
    # sweep orario riscrive `latest_risk` ogni ora e la cancellava. Finché
    # l'AI non l'ha scritta — o se l'ultima volta il modello non ha risposto —
    # si mostra il testo deterministico e si dice che lo è.
    # Lo stesso se il testo parla di una classe che non è più quella di adesso.
    spiegazione = await spiegazioni_repo.leggi_attuale(aoi_id, hazard)
    dall_ai = spiegazione is not None
    analysis = (
        RiskAnalysisDTO.model_validate(spiegazione.analisi)
        if dall_ai and spiegazione is not None and spiegazione.analisi
        else None
    )
    briefing_it: str | None = spiegazione.testo if dall_ai and spiegazione else None
    briefing_is_fallback = briefing_it is None and has_narrative(hazard)
    if briefing_is_fallback:
        briefing_it = deterministic_briefing(
            aoi_id=aoi_id,
            n_cells=len(records),
            cells_by_level=dict(by_level),
            dominant_level=records[0].level.value,
            hazard=hazard,
        )
    # L'inglese segue l'italiano: la traduzione vale solo se è dello stesso
    # racconto che si mostra in italiano, altrimenti il testo deterministico.
    tradotta = await spiegazioni_repo.leggi(aoi_id, hazard, "en") if dall_ai else None
    traduzione_valida = (
        tradotta is not None
        and not tradotta.ripiego
        and spiegazione is not None
        and tradotta.scritta >= spiegazione.scritta
    )
    briefing_en: str | None = tradotta.testo if traduzione_valida and tradotta else None
    briefing_en_is_fallback = briefing_en is None and has_narrative(hazard)
    if briefing_en_is_fallback:
        briefing_en = deterministic_briefing(
            aoi_id=aoi_id,
            n_cells=len(records),
            cells_by_level=dict(by_level),
            dominant_level=records[0].level.value,
            hazard=hazard,
            language="en",
        )
    analysis_en = (
        RiskAnalysisDTO.model_validate(tradotta.analisi)
        if traduzione_valida and tradotta is not None and tradotta.analisi
        else None
    )

    return LatestAssessmentResponse(
        aoi_id=aoi_id,
        hazard_type=hazard,
        horizon=str(rows[0]["horizon"]),
        pipeline_version=str(rows[0]["pipeline_version"]),
        computed_at=rows[0]["computed_at"],
        cells=records,
        cells_high_or_above=high_or_above,
        cells_by_level=dict(by_level),
        briefing_it=briefing_it,
        briefing_is_fallback=briefing_is_fallback,
        briefing_model=spiegazione.modello if dall_ai and spiegazione else None,
        briefing_written_at=spiegazione.scritta if dall_ai and spiegazione else None,
        analysis=analysis,
        briefing_en=briefing_en,
        briefing_en_is_fallback=briefing_en_is_fallback,
        analysis_en=analysis_en,
    )


@router.get("/api/cell/{cell_id}/breakdown", response_model=CellBreakdownResponse)
async def cell_breakdown(
    cell_id: str,
    deps: DepsDep,  # noqa: ARG001 — DI presence
    hazard: HazardType = DEFAULT_HAZARD,
) -> CellBreakdownResponse:
    """Return the current breakdown for ``cell_id``.

    Da `latest_risk`, lo stato corrente, e non dall'ultima riga dello storico.
    Nello storico stanno anche le righe **previsionali** (`horizon` `+72h`),
    scritte dalla corsa notturna dopo l'ultimo sweep: «l'ultima riga» era
    spesso una previsione a tre giorni, e il popup la presentava come il
    valore di adesso — con l'etichetta `v1-forecast+72h` in piccolo sotto il
    numero, dove nessuno la legge.
    """
    async with acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT cell_id, hazard_type, computed_at, horizon, score, class,
                   factors, explanation, pipeline_version,
                   -- NULL = riga scritta prima che la colonna esistesse:
                   -- «non lo sappiamo», che si legge come misurato.
                   COALESCE(measured, true) AS measured
            FROM latest_risk
            WHERE cell_id = $1 AND hazard_type = $2
            """,
            cell_id,
            hazard.value,
        )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"no {hazard.value} breakdown for cell {cell_id!r}",
        )
    factors = _coerce_json(row["factors"])
    explanation = _coerce_json(row["explanation"])
    dati = await dati_di_base_repo.leggi(carica_catalogo(), cell_id, hazard)
    piena = (
        await glofas_repo.piena_della_cella(cell_id, factors.get("discharge_ratio"))
        if hazard is HazardType.FLOOD
        else None
    )
    letto = await radar_per_cella(cell_id, hazard, factors)
    radar = RadarOut(**asdict(letto)) if letto is not None else None
    affidabilita = reliability_from_factors(
        hazard,
        factors,
        dati=dati,
        radar=radar_coverage(letto.punteggio, letto.pioggia_mm) if letto is not None else None,
        measured=bool(row["measured"]),
    )
    return CellBreakdownResponse(
        cell_id=str(row["cell_id"]),
        hazard_type=HazardType(row["hazard_type"]),
        computed_at=row["computed_at"],
        score=float(row["score"]),
        level=str(row["class"]),
        horizon=str(row["horizon"]),
        pipeline_version=str(row["pipeline_version"]),
        factors=factors,
        explanation=explanation,
        measured=bool(row["measured"]),
        dati_di_base=dati,
        completezza=completezza(dati, segnali_da_factors(hazard, factors)),
        affidabilita=(
            AffidabilitaOut.model_validate(affidabilita.as_dict())
            if affidabilita is not None
            else None
        ),
        piena=(
            PienaOut(
                anni=piena.anni,
                picco_m3s=piena.picco_m3s,
                soglie_m3s=piena.soglie_m3s,
                giorno_picco=piena.giorno,
                lettura=lettura_piena(piena),
            )
            if piena is not None
            else None
        ),
        radar=radar,
        contributions=contributions(hazard, factors, explanation),
    )


@router.get("/api/hazards")
async def hazards(response: Response) -> dict[str, Any]:
    """Hazards this deployment can actually score, with their Italian labels.

    Read from the ``hazards`` table rather than from ``HAZARDS__ENABLED``
    (the table is what ``mv_latest_risk`` cross-joins), and filtered to the
    ones that are scorable: a hazard enabled in the table but missing its
    thresholds file would be offered to the SPA selector and then 404 on its
    own legend.
    """
    from limen.data.repos.hazards_repo import scorable_with_labels

    response.headers["Cache-Control"] = "public, max-age=300"
    return {
        "items": [
            {"hazard": hazard.value, "label_it": label}
            for hazard, label in await scorable_with_labels()
        ],
        "default": DEFAULT_HAZARD.value,
    }


@router.get("/api/legend")
async def legend(response: Response, hazard: HazardType = DEFAULT_HAZARD) -> dict[str, Any]:
    """Class cutoffs + Protezione Civile alert colours (presentation only).

    Per hazard: the class cutoffs and the civil-protection mapping live in
    each hazard's own YAML, so a legend built from the landslide file would
    mislabel another hazard's colours.
    """
    from limen.core.scoring.regional_thresholds import load_hazard_thresholds

    response.headers["Cache-Control"] = "public, max-age=3600"
    try:
        t = load_hazard_thresholds(hazard)
    except FileNotFoundError:
        # Il nome è valido nell'enum ma questo deployment non lo configura:
        # è un 404, non un errore del server.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"nessuna legenda per il pericolo {hazard.value!r} in questo deployment",
        ) from None
    pc = t.pc_alert
    levels = {
        "none": "None",
        "low": "Low",
        "moderate": "Moderate",
        "high": "High",
        "very_high": "VeryHigh",
    }
    return {
        "classes": [
            {
                "level": level,
                "lo": getattr(t.classes, key).lo,
                "hi": getattr(t.classes, key).hi,
                "pc_alert": getattr(pc, key),
            }
            for key, level in levels.items()
        ],
        "model_version": t.model_version,
        # Model card for the public "Il modello, spiegato" page (issue #16):
        # the exact versioned weights/thresholds so the SPA draws its charts
        # from the YAML source of truth, never hard-coded numbers in the TSX.
        # Built by the thresholds object, not here: the blocks differ per
        # hazard, and an endpoint that reached into them would need a branch
        # per danger and would break on the first one without a Caine block.
        "model": t.model_card(),
    }


@router.get("/api/report/national")
async def national_report_endpoint(
    response: Response, app_cache: CacheDep, hazard: HazardType = DEFAULT_HAZARD
) -> dict[str, Any]:
    """Aggregated national picture — same payload as the MCP tool.

    ``hazard`` picks the leading one (the headline totals and the top cells);
    the ``hazards`` and ``cascades`` sections cover every scorable hazard no
    matter what is passed, so a client that wants the whole picture does not
    need one call per danger.

    Calcolato una volta per sweep e per pericolo (``core.read_cache``): da
    solo costava 26-37 s, e ogni visitatore lo ricalcolava.
    """
    from limen.core.read_cache import cached_national_report

    read = await cached_national_report(app_cache, hazard.value)
    if read.stale:
        # L'ultimo quadro riuscito, servito perché il calcolo è fallito.
        response.headers["X-Limen-Stale"] = "true"
        response.headers["Cache-Control"] = "no-store"
    else:
        # The picture changes at most hourly; 60 s keeps repeat navigation
        # instant without hiding fresh sweeps.
        response.headers["Cache-Control"] = "public, max-age=60"
    report: dict[str, Any] = read.value
    return report


@router.get("/api/cell/{cell_id}/multi-hazard")
async def cell_multi_hazard(response: Response, cell_id: str) -> dict[str, Any]:
    """Every hazard scored on one cell, worst first — the map's multi view.

    The tile carries the worst hazard and the class, which is enough to colour
    a cell but not to explain it: a popup opened from the "tutti i pericoli"
    view needs all of them, and asking per hazard would be N requests for one
    click.
    """
    from limen.mcp.tools import multi_hazard_summary

    response.headers["Cache-Control"] = "public, max-age=60"
    try:
        return await multi_hazard_summary(cell_id=cell_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from None


@router.get("/api/shadow/summary")
async def shadow_summary(
    response: Response, aoi: str | None = None, since: str | None = None
) -> dict[str, Any]:
    """Champion (V1) vs shadow challenger (ML) diagnostics (issue #4/#26).

    NON-authoritative: the ML challenger never drives alerts. The frontend
    renders this behind the authenticated dashboard, clearly labelled as
    diagnostics. Reuses the same aggregation as ``limen shadow-report``.
    """
    from datetime import UTC, datetime

    from limen.data.repos.catalogo_verita_repo import landslide_overlay
    from limen.ml.shadow import DEFAULT_SINCE, collect_shadow_summary

    cutoff = DEFAULT_SINCE
    if since:
        try:
            cutoff = datetime.fromisoformat(since)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="`since` must be ISO 8601",
            ) from exc
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=UTC)
        # Pre-fix rows (rain features at zero, 7d19fe4) must never be judged.
        cutoff = max(cutoff, DEFAULT_SINCE)

    response.headers["Cache-Control"] = "public, max-age=300"
    overlay = await landslide_overlay()
    async with acquire() as conn:
        summary = await collect_shadow_summary(conn, since=cutoff, aoi_filter=aoi, overlay=overlay)

    return {
        "since": summary.since.isoformat(),
        "aoi_filter": summary.aoi_filter,
        "model_versions": summary.model_versions,
        "forbice_q90": summary.forbice_q90,
        "total_pairs": summary.total_pairs,
        "regions": [
            {
                "aoi_id": s.aoi_id,
                "aoi_name": s.aoi_name,
                "n": s.n,
                "mean_abs_div": s.mean_abs_div,
                "p95_abs_div": s.p95_abs_div,
                "max_abs_div": s.max_abs_div,
                "correlation": s.correlation,
                "class_agreement": s.class_agreement,
            }
            for s in summary.stats
        ],
        "truth_events": [
            {
                "cell_id": r["cell_id"],
                "aoi_id": r["aoi_id"],
                "aoi_name": r["aoi_name"],
                "event_time": r["event_time"].isoformat(),
                "champion_score": (
                    float(r["champion_score"]) if r["champion_score"] is not None else None
                ),
                "ml_probability": (
                    float(r["ml_probability"]) if r["ml_probability"] is not None else None
                ),
            }
            for r in summary.truth_rows
        ],
    }


_CELL_OBSERVED_SQL = """
SELECT computed_at, score, class
FROM risk_assessments
WHERE cell_id = $1
  AND hazard_type = $3
  AND horizon NOT LIKE '+%'
  AND computed_at >= now() - make_interval(hours => $2::int)
ORDER BY computed_at
"""

#: Dallo stato previsionale corrente (057), non dallo storico: lì le righe
#: previsionali si accumulano corsa dopo corsa, e prima le teneva pulite solo
#: un DELETE che attraversava tutte le partizioni. Stessa forma di risposta —
#: `computed_at` è l'ora della corsa, `horizon` lo scostamento.
_CELL_FORECAST_SQL = """
SELECT run_at AS computed_at, '+' || horizon_h || 'h' AS horizon, score, class
FROM latest_forecast
WHERE cell_id = $1 AND hazard_type = $2 AND target_at > now()
  AND measured IS NOT FALSE
ORDER BY horizon_h
"""


_CELL_CENTROID_SQL = """
SELECT ST_X(ST_Centroid(geom)) AS lon, ST_Y(ST_Centroid(geom)) AS lat
FROM grid_cells WHERE id = $1
"""


@router.get("/api/cell/{cell_id}/rain-outlook")
async def cell_rain_outlook(cell_id: str, response: Response, deps: DepsDep) -> dict[str, Any]:
    """La pioggia delle prossime 48 ore sul centro della cella (#159).

    Dalla nostra istanza Open-Meteo, non dal browser verso l'API pubblica.
    ``outlook`` è ``null`` quando la fonte non risponde: il riquadro deve poter
    dire «non lo so» invece di «niente pioggia».
    """
    async with acquire() as conn:
        row = await conn.fetchrow(_CELL_CENTROID_SQL, cell_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"cella sconosciuta: {cell_id}")
    outlook = await deps.openmeteo.get_rain_outlook(lon=row["lon"], lat=row["lat"])
    # Mezz'ora: la previsione oraria non cambia più spesso, e una mappa
    # pubblica non deve tradurre ogni clic in una richiesta al servizio meteo.
    response.headers["Cache-Control"] = "public, max-age=1800" if outlook else "no-store"
    return {"cell_id": cell_id, "hours": 48, "outlook": outlook}


@router.get("/api/cell/{cell_id}/rain-models")
async def cell_rain_models(cell_id: str, response: Response, deps: DepsDep) -> dict[str, Any]:
    """La pioggia delle prossime 72 ore sulla cella secondo cinque modelli meteo.

    Il punteggio legge un modello solo; questa è la forbice che quel numero
    nasconde. ``modelli`` tiene solo i modelli con la serie completa, dal più
    asciutto al più piovoso, ed è vuoto quando la fonte non risponde.
    ``requested`` (#859) dice di ogni modello chiesto se c'era e, se no,
    perché: ``empty`` (nessun valore), ``gappy`` (ore mancanti),
    ``stalled`` (corsa ferma: fuori dalla forbice anche con le ore piene) o
    ``no_response`` (la fonte non ha risposto). Un modello che manca si dice,
    non si nasconde.
    """
    async with acquire() as conn:
        row = await conn.fetchrow(_CELL_CENTROID_SQL, cell_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"cella sconosciuta: {cell_id}")
    per_modello = await exclude_stalled(
        await deps.openmeteo.get_rain_by_model(
            lon=row["lon"], lat=row["lat"], models=SPREAD_MODELS
        ),
        deps.weather_health,
    )
    presenti = [m for m in per_modello or [] if m.mm is not None]
    response.headers["Cache-Control"] = "public, max-age=1800" if presenti else "no-store"
    modelli = [
        {"id": m.model, "nome": NOMI_MODELLI[m.model], "mm": round(m.mm, 1)}
        for m in sorted(presenti, key=lambda m: m.mm or 0.0)
        if m.mm is not None
    ]
    if per_modello is None:
        requested: list[dict[str, Any]] = [
            {
                "id": m,
                "nome": NOMI_MODELLI[m],
                "available": False,
                "reason": "no_response",
                "valid_hours": 0,
            }
            for m in SPREAD_MODELS
        ]
    else:
        requested = [
            {
                "id": m.model,
                "nome": NOMI_MODELLI[m.model],
                "available": m.mm is not None,
                "reason": m.reason,
                "valid_hours": m.valid_hours,
            }
            for m in per_modello
        ]
    return {"cell_id": cell_id, "hours": 72, "modelli": modelli, "requested": requested}


@router.get("/api/aoi/{aoi_id}/spiegazione")
async def aoi_spiegazione(
    aoi_id: str, response: Response, hazard: HazardType = DEFAULT_HAZARD
) -> dict[str, Any]:
    """La spiegazione scritta dall'AI per una regione e un pericolo.

    ``spiegazione`` è ``null`` finché il modello non l'ha scritta, o se
    l'ultima volta non ha risposto, o se il testo parla di una classe che la
    regione non ha più: un testo deterministico non va
    attribuito all'AI.
    """
    s = await spiegazioni_repo.leggi_attuale(aoi_id, hazard)
    response.headers["Cache-Control"] = "public, max-age=300"
    if s is None:
        return {"aoi_id": aoi_id, "hazard_type": hazard.value, "spiegazione": None}
    return {
        "aoi_id": aoi_id,
        "hazard_type": hazard.value,
        "spiegazione": {
            "testo": s.testo,
            "modello": s.modello,
            "scritta": s.scritta.isoformat(),
            "livello": s.livello,
            "analisi": s.analisi,
        },
    }


#: Le corse dello sweep da cui si legge il modello meteo usato: più vecchie di
#: così non dicono che cosa usa lo sweep adesso.
_FINESTRA_METEO_SWEEP = timedelta(days=1)


@router.get("/api/provenienza")
async def provenienza(response: Response, deps: DepsDep) -> dict[str, Any]:
    """Da dove vengono i numeri della mappa: chi calcola, con che meteo,
    cosa fanno oggi ML e AI. Lo stato reale della configurazione, non una
    descrizione — se uno sfidante si accende, questa risposta cambia."""
    cfg = deps.settings
    pai = catalogo_per(cfg.geodati.mosaico_pai).voce("pai_frana")
    async with acquire() as conn:
        nodi = await conn.fetchval(
            "SELECT count(*) FROM (SELECT DISTINCT node_lon, node_lat FROM rain_ens_forecast) n"
        )
    corse = await job_runs_repo.latest_weather_per_scope(
        JOB_HOURLY_MONITORING, within=_FINESTRA_METEO_SWEEP
    )
    response.headers["Cache-Control"] = "public, max-age=300"
    sfidante = challenger_kind(cfg)
    return {
        "motore": champion_kind(cfg).value,
        "sfidante": sfidante.value if sfidante is not None else None,
        "sfidante_ml_attivo": sfidante is ScoringEngineKind.ML,
        "meteo_modello": operational_model(cfg.openmeteo) or "best_match",
        # Il modello che ha risposto davvero all'ultimo sweep, per regione e
        # pericolo, con i ripieghi e i loro perché (#859).
        "weather_sweep": sweep_weather(
            SweepWeatherRun(
                aoi_id=c.scope or "",
                hazard=c.metrics.get("hazard"),
                at=c.finished_at,
                meteo=c.metrics["meteo"],
            )
            for c in corse
            if isinstance(c.metrics.get("meteo"), dict)
        ),
        "correttore_pioggia": {
            "stato": "raccolta_dati",
            "nodi_raccolti": int(nodi or 0),
            "nodi_obiettivo": NODI_CORRETTORE,
        },
        "spiegazioni_modello": cfg.llm.models.briefing or None,
        # Il mosaico PAI si sceglie in configurazione (#670), e con lui licenza
        # e citazione: la pagina Fonti le prende da qui.
        "pai_frana": {"licenza": pai.licenza, "attribuzione": pai.attribuzione},
    }


@cache
def _raggio_nodo_fwi() -> float:
    """Metà diagonale del reticolo FWI: la distanza massima fra un punto e il
    suo nodo. Dal file dell'incendio, che è dove il passo è deciso."""
    soglie = load_hazard_thresholds(HazardType.WILDFIRE)
    if not isinstance(soglie, WildfireThresholds):
        raise TypeError(f"soglie incendio inattese: {type(soglie).__name__}")
    return soglie.fwi.node_spacing_deg * math.sqrt(2) / 2 + 1e-6


@router.get("/api/cell/{cell_id}/fwi-normale")
async def cell_fwi_normale(
    cell_id: str,
    response: Response,
    fwi: float = Query(..., ge=0, le=500),
    month: int = Query(..., ge=1, le=12),
) -> dict[str, Any]:
    """A che percentile cade ``fwi`` fra i giorni di ``month`` in questo punto.

    Dalla climatologia di `limen fwi-climatology` (migrazione 061). Risponde
    alla domanda che la classe assoluta non dice: è alto **rispetto al
    solito**? ``normale`` è ``null`` finché la climatologia di quel nodo non
    è stata calcolata — non lo so, non «nella norma».
    """
    async with acquire() as conn:
        row = await conn.fetchrow(_CELL_CENTROID_SQL, cell_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"cella sconosciuta: {cell_id}")
    clim = await fwi_climatology_repo.per_punto(
        row["lon"], row["lat"], month, raggio=_raggio_nodo_fwi()
    )
    response.headers["Cache-Control"] = "public, max-age=3600"
    if clim is None:
        return {"cell_id": cell_id, "normale": None}
    q = clim.quantiles
    return {
        "cell_id": cell_id,
        "normale": {
            "percentile": round(percentile(fwi, q), 1),
            "mediana": q[10],
            "p90": q[18],
            "giorni": clim.days,
            "anni": [clim.year_from, clim.year_to],
        },
    }


@router.get("/api/cell/{cell_id}/history")
async def cell_history(
    cell_id: str,
    response: Response,
    hours: int = 72,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[str, Any]:
    """Per-cell risk trend: observed (past `hours`) + forecast (+24/48/72h) (#41).

    Forecast rows carry the run time in ``computed_at`` and the offset in
    ``horizon`` (e.g. ``+48h``); the target time is ``computed_at + offset``.
    """
    response.headers["Cache-Control"] = "public, max-age=120"
    async with acquire() as conn:
        obs = await conn.fetch(_CELL_OBSERVED_SQL, cell_id, hours, hazard.value)
        fc = await conn.fetch(_CELL_FORECAST_SQL, cell_id, hazard.value)

    observed = [
        {"t": r["computed_at"].isoformat(), "score": float(r["score"]), "level": r["class"]}
        for r in obs
    ]
    forecast: list[dict[str, Any]] = []
    for r in fc:
        offset_h = int(str(r["horizon"]).lstrip("+").rstrip("h") or 0)
        target = r["computed_at"] + timedelta(hours=offset_h)
        forecast.append({"t": target.isoformat(), "score": float(r["score"]), "level": r["class"]})
    forecast.sort(key=lambda x: x["t"])
    return {"observed": observed, "forecast": forecast}


@router.get("/api/cell/{cell_id}/forecast-runs")
async def cell_forecast_runs(
    cell_id: str,
    response: Response,
    deps: DepsDep,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[str, Any]:
    """Le ultime corse previsionali archiviate per la cella (#843).

    Stessa forma di `/api/comune/{istat}/forecast-runs`; `stored` falso è
    «sotto Moderato o non archiviata», non «Basso».
    """
    from datetime import UTC, datetime

    response.headers["Cache-Control"] = "public, max-age=300"
    cfg = deps.settings.scheduler
    return await forecast_runs_repo.forecast_runs(
        hazard=hazard.value,
        ore_utc=cfg.forecast_cells_hours_utc,
        minuto=cfg.forecast_cells_minute,
        adesso=datetime.now(UTC),
        cell_id=cell_id,
    )


@router.get("/api/cell/{cell_id}/forecast-horizons")
async def cell_forecast_horizons(
    cell_id: str,
    response: Response,
    hazard: HazardType = DEFAULT_HAZARD,
) -> dict[str, Any]:
    """La previsione corrente della cella a +24/+48/+72 h, per la scheda (#843).

    Ogni scadenza ha uno `state`: ``forecast`` (valore e classe),
    ``unmeasured`` (grigio, senza numero), ``below`` (corsa riuscita, sotto
    Moderato) o ``unknown`` (nessuna corsa la copre).
    """
    from datetime import UTC, datetime

    response.headers["Cache-Control"] = "public, max-age=300"
    return await cell_forecast_repo.cell_horizons(
        cell_id=cell_id, hazard=hazard.value, now=datetime.now(UTC)
    )


@router.get("/api/shadow/reliability")
async def shadow_reliability(
    response: Response, aoi: str | None = None, since: str | None = None
) -> dict[str, Any]:
    """ML challenger calibration curve (issue #30/#26). NON-authoritative.

    Gated on data: with too few real landslide outcomes the diagram is noise, so
    ``sufficient`` is False and the frontend shows an insufficient-data state.
    """
    from datetime import UTC, datetime

    from limen.config.settings import Settings
    from limen.data.repos.catalogo_verita_repo import landslide_overlay
    from limen.ml.shadow import DEFAULT_SINCE, collect_reliability

    cutoff = DEFAULT_SINCE
    if since:
        try:
            cutoff = datetime.fromisoformat(since)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="`since` must be ISO 8601",
            ) from exc
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=UTC)
        cutoff = max(cutoff, DEFAULT_SINCE)

    response.headers["Cache-Control"] = "public, max-age=300"
    overlay = await landslide_overlay()
    async with acquire() as conn:
        rel = await collect_reliability(
            conn,
            since=cutoff,
            aoi_filter=aoi,
            radius_m=Settings().verify.match_radius_m,
            overlay=overlay,
        )
    return {
        "sufficient": rel.sufficient,
        "n_positives": rel.n_positives,
        "min_positives": rel.min_positives,
        "bins": [
            {
                "lo": b.lo,
                "hi": b.hi,
                "predicted_mean": b.predicted_mean,
                "observed_freq": b.observed_freq,
                "count": b.count,
            }
            for b in rel.bins
        ],
    }
