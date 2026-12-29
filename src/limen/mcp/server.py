"""``limen-ops`` MCP server — Limen itself as agent tools.

Thin wrapper around :mod:`limen.mcp.tools`, served by limen-agents'
``create_server`` on the official MCP SDK; the tool bodies live there
(testable without the SDK). Read tools are open; ``run_monitor`` is
gated by ``MCP_ADMIN_TOKEN`` (fail-closed). Designed to be registered in an
agent gateway (e.g. OpenClaw) next to ``idrogeo-mcp`` and ``geoserver-mcp``.

With ``MCP__DATI_APERTI`` (on by default) the server also carries
limen-agents' fourteen read-only tools on the open data (radar rain, IFFI
landslides, earthquakes, fire danger, FIRMS, GloFAS, Copernicus EMS, EGMS,
``evidence``, ``check_numbers``), with their rules in the instructions.

Run via ``limen mcp-serve`` (stdio, default) or
``limen mcp-serve --transport http`` (streamable HTTP on :8766).
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from typing import Any

from limen.core.logging import get_logger
from limen.data.db import lifespan_pool
from limen.mcp.tools import (
    AdminAuthError,
    build_static_report,
    bulletin_archive,
    case_check,
    case_list,
    cell_breakdown,
    checks_status,
    comune_risk,
    cycle_start,
    cycle_status,
    ems_attivazioni,
    ems_registro_comuni,
    event_record,
    export,
    hazards,
    landslide_zone_rain,
    multi_hazard_summary,
    national_report,
    radar_area_summary,
    radar_official_alert,
    radar_rain_ahead,
    radar_rain_at,
    radar_rarity,
    radar_status,
    radar_storm_now,
    rain_before_landslides,
    recent_alerts,
    risk_summary,
    run_forecast_history,
    run_monitor,
    satellite_images_start,
    satellite_images_status,
    satellite_start,
    satellite_status,
    text_context,
    text_save,
    top_comuni,
    top_risk_cells,
)

log = get_logger(__name__)

SERVER_NAME = "limen-ops"
SERVER_INSTRUCTIONS = """limen-ops — operational tools over the Limen landslide-risk system.

`hazard?` accepts landslide | flood | wildfire and defaults to landslide.
Call hazards() first to see which ones this deployment actually scores: a
valid name that is not enabled here returns an empty result, and an unknown
name returns an error naming the valid ones.

Read tools (open):
* risk_summary(aoi_id?, hazard?) → latest per-AOI assessment summary (cells
  per level, max score, when). ``not_measured`` cells had no input data: their
  zero is not calm.
* top_risk_cells(limit?, aoi_id?, hazard?) → national ranking of the
  highest-risk cells from the latest assessments.
* cell_breakdown(cell_id, hazard?) → per-component breakdown (S/M/E/F/H/K) +
  the Italian briefing for one cell.
* recent_alerts(threshold?, since_hours?, limit?, hazard?) → cells at/above a
  level in the recent window.
* national_report(hazard?) → aggregated national picture (per-region
  summary, national top cells, ML shadow top, 24h alert counts) + a
  deterministic Italian rendering in `report_it`. `hazard` picks the leading
  one; `hazards` and `cascades` cover all of them regardless.
* multi_hazard_summary(cell_id? | aoi_id?) → one place, every hazard. Use
  this for "what is threatening here", not N calls to the per-hazard tools.
  ``measured: false`` (or ``not_measured`` cells) means the data was missing:
  never read that score as "no hazard".
* landslide_zone_rain(cell_id | istat_code, hours?, until?) → rain measured by
  the regional gauges (Lombardy, Trentino) near a landslide zone — a cell, or
  the PAI/IFFI cells of a comune — with 1/3/6/24/72 h totals and the rain
  event against the Caine trigger threshold of its macroregion. Rain is
  never asked for a bare coordinate: always for a landslide zone. Outside
  the archived networks the answer is "non coperto", never zero; with
  unmeasured hours inside the event the ratio is a lower bound ("almeno").
  The archive is nightly: for the last hours use the radar tools.
* rain_before_landslides(cell_id | istat_code, since?, until?, hours_before?)
  → the zone's dated landslides (e-ITALICA, FraneItalia, fact check) and the
  gauge rain before each, against the same threshold. Cite the gauge's
  `attribuzione` (Meteotrentino is CC BY 4.0).
* top_comuni(limit?, aoi_id?) e comune_risk(istat_code) → rollup per comune,
  su tutti i pericoli (migrazione 051).
  **Landslide only**: the rollup view is pinned to it, so passing another
  hazard returns an error rather than mislabelled numbers.
* situation(istat_code | cell_id | aoi_id) → the situation of a comune, a
  1 km cell or a region (format limen.situation 1.1, exactly one argument):
  per hazard the current class (null when not measured: never read it as
  calm), the 72 h forecast peak, sources, attributions and the disclaimer;
  for a comune also the DPC alert of the zone, ISPRA exposure and verified
  events (null for a cell or a region: ask the comune). Not an official
  warning.
* ems_attivazioni() e ems_registro_comuni(codice) → le attivazioni alluvionali
  Copernicus EMS e, per una, i comuni toccati con i km² d'acqua osservata.
  Acqua vista dal satellite dopo l'evento (un limite inferiore), mai
  un'allerta: cita `attribuzione` e `avvertenza`.
* satellite_images_status(set_id?) → the saved Sentinel photos before and
  after an event, and the running job. An image that is missing has its
  missing_reason; at 10 m a small landslide or flood may not be visible, so
  never read a photo as "nothing happened". `water` is the flood Copernicus GFM
  saw: flood_km2 is a minimum, for observable_pct of the land only. With status
  not_observable, no_pass, not_yet or failed, or with water null (never looked
  for), it is not known: never say "no flood". Not an official warning.
* satellite_status(analysis_id?) → what the TerraMind model saw on satellite
  images after an event. outcome is observed (event_km2 is an estimate: give
  visible_pct, caution and credit with it), not_observed or not_run (it is not
  known, reason says why): report these two as they are, never as "no damage".
  Zero km² does not prove that nothing happened.
* checks_status() → the forecast checks: what data each one waits for, its state
* cycle_status() → are scores and forecasts fresh enough to publish
  (`pronto`), what is late, and the jobs this server started.
* text_context(aoi_id?, hazard?) → without aoi_id, the regions whose text is
  to be written; with it, the numbers, the writing rules and the
  deterministic text of one region. Follow `regole` to the letter.
* case_list(hazard?, days?, limit?) → verified events, each next to what Limen
  and the DPC bulletin said the day before. `caso` says who warned; `mancano`
  names the missing data: a missing forecast or bulletin is never "no
  warning". Cite `attribuzione`.
* case_check(istat_codes, hazard, when) → the same for an event not recorded
  yet. `when` needs its UTC offset; several ISTAT codes go comma separated.

Admin tools (MCP_ADMIN_TOKEN, fail-closed):
* run_monitor(aoi_id, admin_token, cell_limit?, hazard?) → run the full
  monitoring workflow once for an AOI. It computes and saves the scores, and
  never sends or records an alert: an empty `dispatched_alerts` is not calm.
  Read risk_summary after it: `high_or_above`, `moderate`, `not_measured`.
  The hourly sweep sends the alerts.
* build_report(admin_token) → generate the static HTML risk report once
  (idempotent). Recurring builds already run via APScheduler. Landslide only.
* forecast_history(admin_token, aoi_ids?, hazard?) → persist the per-cell
  forecast trend (+24/48/72h) used by the sidebar / report charts.
* cycle_start(admin_token) → bring scores and forecasts up to date, in the
  background. Then poll cycle_status.
* text_save(admin_token, aoi_id, hazard, livello, testo, testo_en?, modello?)
  → save the text of a region. `livello` is the one text_context gave. A
  number that is not in the data, or a class changed in the meantime, is
  refused with `motivi`: fix it or leave the deterministic text.
* export(admin_token) → snapshot of the data for the static site, checked and
  never published, in the background.
* event_record(admin_token, slug, hazard, event, sources) → record a verified
  event. `event`: quando (with offset), precisione_ora (T1 hour known, T2 half
  day, T3 day only), luogo, comuni (ISTAT codes), regione?, lon?/lat? with
  precisione_luogo. `sources`: each with testata, titolo, url, data; two
  different outlets, or one with "istituzionale": true. Limen computes the
  measure and the outcome; an event already recorded is not rewritten.
* satellite_images_start(admin_token, istat_code, hazard, when) → ask for the
  Sentinel photos (optical and radar, before and after) of one municipality
  around an event, in the background; `when` with its offset. Costs about 50
  units of the monthly Copernicus cap (the GFM water map costs none); asking
  again a few days later only fetches what was missing. Then poll satellite_images_status.
* satellite_start(admin_token, istat_code, hazard, when) → analyse the satellite
  images of one municipality after a flood or a wildfire (landslides have no
  model: use the photos). Takes minutes and up to a few hundred units of the
  monthly Copernicus cap, so only for a verified event worth a report. Then
  poll satellite_status.
* bulletin_archive(admin_token, from_day?, to_day?) → import the past DPC
  bulletins, each one once.

Events (experimental, MCP__EVENTI=true; poll only): events/list and
events/poll serve limen.alert.dispatched, limen.risk.class_changed and
limen.source.unmeasured, each a Limen estimate and never an official warning.

With idrogeo-mcp (ISPRA IdroGEO data, registered next to this server):
* cite the `source` field of each idrogeo-mcp answer as it is, not a generic
  "ISPRA": IFFI and events are CC BY-SA 4.0, the risk indicators CC BY 4.0;
* before giving an answer with IdroGEO numbers, call idrogeo-mcp
  `check_answer` with your draft and the tool results, and fix any number it
  lists (it checks that a number exists in the data, not that it is said of
  the right thing);
* when you talk about a municipality's landslides, call `data_reliability`
  (or read `affidabilita_iffi` from comune_risk) and say its limits: few
  mapped landslides where IFFI is poorly surveyed do not mean safe ground.

Scores come from the deterministic/ML engine and are never altered here:
these tools read and trigger, they do not decide.
"""


async def tool_radar_rain_at(lon: float, lat: float, hours: int = 1) -> dict[str, Any]:
    """DPC radar: rain of the last 1/3/6/12/24 h at a point (mm), with its frame
    and how far the radar can be trusted there. {} = not measured, not dry."""
    return await radar_rain_at(lon, lat, hours)


async def tool_radar_area_summary(
    west: float, south: float, east: float, north: float, hours: int = 1
) -> dict[str, Any]:
    """DPC radar: rain over a lon/lat box — max, mean, km² over thresholds."""
    return await radar_area_summary(west, south, east, north, hours)


async def tool_radar_storm_now(
    west: float | None = None,
    south: float | None = None,
    east: float | None = None,
    north: float | None = None,
) -> dict[str, Any]:
    """DPC radar: storms (≥ 10 mm/h) on the newest frame and where they move."""
    return await radar_storm_now(west, south, east, north)


async def tool_radar_rain_ahead(
    lon: float, lat: float, minutes: int = 60, mm: float = 20.0
) -> dict[str, Any]:
    """DPC radar NOWCAST (a forecast, 5-120 min): rain ahead at a point and the
    chance of at least `mm`. Good on where the rain goes, poor on peaks."""
    return await radar_rain_ahead(lon, lat, minutes, mm)


async def tool_radar_official_alert(
    lon: float | None = None, lat: float | None = None, place: str | None = None
) -> dict[str, Any]:
    """The official DPC criticality bulletin level, today and tomorrow."""
    return await radar_official_alert(lon, lat, place)


async def tool_radar_rarity(lon: float, lat: float, hours: int, mm: float) -> dict[str, Any]:
    """How rare `mm` of rain in 1/3/6/24 h is at a place (return period, years)."""
    return radar_rarity(lon, lat, hours, mm)


async def tool_radar_status(lon: float | None = None, lat: float | None = None) -> dict[str, Any]:
    """Which DPC radars are reported on/off (a hint, not proof)."""
    return await radar_status(lon, lat)


async def tool_landslide_zone_rain(
    cell_id: str | None = None,
    istat_code: str | None = None,
    hours: int = 72,
    until: str | None = None,
) -> dict[str, Any]:
    """Gauge rain near a landslide zone (cell or comune) against the trigger threshold."""
    return await landslide_zone_rain(cell_id, istat_code, hours, until)


async def tool_rain_before_landslides(
    cell_id: str | None = None,
    istat_code: str | None = None,
    since: str = "2009-01-01",
    until: str | None = None,
    hours_before: int = 72,
) -> dict[str, Any]:
    """A zone's dated landslides and the gauge rain in the hours before each."""
    return await rain_before_landslides(cell_id, istat_code, since, until, hours_before)


async def tool_risk_summary(
    aoi_id: str | None = None, hazard: str | None = None
) -> list[dict[str, Any]]:
    """Latest assessment summary per AOI (all AOIs when omitted)."""
    return await risk_summary(aoi_id, hazard)


async def tool_top_risk_cells(
    limit: int = 10, aoi_id: str | None = None, hazard: str | None = None
) -> list[dict[str, Any]]:
    """Highest-risk cells from the latest assessments (national ranking)."""
    return await top_risk_cells(limit=limit, aoi_id=aoi_id, hazard=hazard)


async def tool_cell_breakdown(cell_id: str, hazard: str | None = None) -> dict[str, Any]:
    """Per-component breakdown + Italian briefing for one cell."""
    return await cell_breakdown(cell_id, hazard)


async def tool_recent_alerts(
    threshold: str = "Moderate",
    since_hours: int = 24,
    limit: int = 50,
    hazard: str | None = None,
) -> list[dict[str, Any]]:
    """Cells at/above a risk level in the recent window."""
    return await recent_alerts(
        threshold=threshold, since_hours=since_hours, limit=limit, hazard=hazard
    )


async def tool_hazards() -> dict[str, Any]:
    """Hazards this deployment can score. Call before passing `hazard`."""
    return await hazards()


async def tool_national_report(hazard: str | None = None) -> dict[str, Any]:
    """Aggregated national picture + Italian rendering (report_it)."""
    return await national_report(hazard)


async def tool_multi_hazard_summary(
    cell_id: str | None = None, aoi_id: str | None = None
) -> dict[str, Any]:
    """Cross-hazard picture for one cell or one AOI. Give exactly one."""
    return await multi_hazard_summary(cell_id=cell_id, aoi_id=aoi_id)


async def tool_comune_risk(istat_code: str) -> dict[str, Any]:
    """Rollup di un comune su tutti i pericoli: peggiore, conteggi, esposizione."""
    return await comune_risk(istat_code)


async def tool_top_comuni(limit: int = 10, aoi_id: str | None = None) -> list[dict[str, Any]]:
    """Comuni ordinati dal peggiore fra tutti i pericoli.

    Solo quelli da Moderato in su: possono essere meno di ``limit``, anche nessuno.
    """
    return await top_comuni(limit=limit, aoi_id=aoi_id)


async def tool_ems_attivazioni() -> dict[str, Any]:
    """Attivazioni alluvionali Copernicus EMS in catalogo (acqua osservata, non allerte)."""
    return await ems_attivazioni()


async def tool_ems_registro_comuni(codice: str) -> dict[str, Any]:
    """Comuni toccati dall'acqua osservata di un'attivazione EMS, km² per comune."""
    return await ems_registro_comuni(codice)


async def tool_situation(
    istat_code: str | None = None,
    cell_id: str | None = None,
    aoi_id: str | None = None,
) -> dict[str, Any]:
    """La situazione (limen.situation 1.1) di un comune, una cella o una regione: uno solo.

    Classi (null se non misurato), picco a 72 h, fonti.
    """
    from limen.core.situation import load_object_situation

    scelti = [
        (kind, value)
        for kind, value in (("comune", istat_code), ("cell", cell_id), ("aoi", aoi_id))
        if value
    ]
    if len(scelti) != 1:
        return {"error": "give exactly one of istat_code, cell_id, aoi_id"}
    kind, object_id = scelti[0]
    situation = await load_object_situation(kind, object_id)
    if situation is None:
        return {"error": f"{kind} {object_id!r} not found"}
    return situation.model_dump(mode="json")


async def describe_application(
    protocol_version: str = "1.1",  # noqa: ARG001 - argomento del protocollo, risposta unica
) -> dict[str, Any]:
    """OpenDecision: Limen come situation room, con i suoi ambiti, criteri e controlli."""
    from limen import __version__
    from limen.core.opendecision import describe

    return describe(__version__)


async def gather_evidence(
    protocol_version: str,
    object: dict[str, Any],
    question: str = "",  # noqa: ARG001 - Limen porta lo stato del comune, non legge la domanda
    domain: str = "",
    options: list[dict[str, Any]] | None = None,  # noqa: ARG001 - le opzioni non si valutano
) -> dict[str, Any]:
    """OpenDecision: prove con fonte e data su un comune, una cella o una regione.

    `question` e `options` non si leggono: Limen non valuta né ordina le opzioni.
    """
    from limen.core.opendecision import gather_evidence as raccogli

    return await raccogli(protocol_version, object, domain)


async def on_decision(protocol_version: str, decision: dict[str, Any]) -> dict[str, Any]:
    """OpenDecision: il link all'oggetto e il suo CAP 1.2, restituito e mai inviato.

    Limen non conserva niente.
    """
    from limen.core.opendecision import on_decision as notifica

    return await notifica(protocol_version, decision)


async def report_outcome(protocol_version: str, decision: dict[str, Any]) -> dict[str, Any]:
    """OpenDecision: propone gli eventi verificati prima e dopo la firma."""
    from limen.core.opendecision import report_outcome as esito

    return await esito(protocol_version, decision)


async def tool_run_monitor(
    aoi_id: str,
    admin_token: str,
    cell_limit: int | None = None,
    hazard: str | None = None,
) -> dict[str, Any]:
    """Run the monitoring workflow once for an AOI (admin only).

    It saves the scores and never sends an alert: an empty ``dispatched_alerts``
    is not calm. Read risk_summary after it, ``not_measured`` included.
    """
    try:
        return await run_monitor(
            aoi_id, admin_token=admin_token, cell_limit=cell_limit, hazard=hazard
        )
    except AdminAuthError as exc:
        log.warning("limen.mcp.run_monitor_denied", reason=str(exc))
        return {"aoi_id": aoi_id, "error": str(exc)}


async def tool_build_report(admin_token: str) -> dict[str, Any]:
    """Generate the static HTML risk report once, on demand (admin only)."""
    try:
        return await build_static_report(admin_token=admin_token)
    except AdminAuthError as exc:
        log.warning("limen.mcp.build_report_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_forecast_history(
    admin_token: str,
    aoi_ids: list[str] | None = None,
    hazard: str | None = None,
) -> dict[str, Any]:
    """Persist the per-cell forecast trend for the UI charts (admin only)."""
    try:
        return await run_forecast_history(admin_token=admin_token, aoi_ids=aoi_ids, hazard=hazard)
    except AdminAuthError as exc:
        log.warning("limen.mcp.forecast_history_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_cycle_status() -> dict[str, Any]:
    """Whether scores and forecasts are fresh enough to publish, and the running jobs."""
    return await cycle_status()


async def tool_checks_status() -> dict[str, Any]:
    """The forecast checks: what data each one waits for, its state and last result."""
    return await checks_status()


async def tool_satellite_images_status(set_id: str | None = None) -> dict[str, Any]:
    """The saved satellite photos (newest first) and the state of the running request."""
    return await satellite_images_status(set_id)


async def tool_satellite_status(analysis_id: str | None = None) -> dict[str, Any]:
    """What the satellite model saw after an event: observed, not observed or not run."""
    return await satellite_status(analysis_id)


async def tool_text_context(aoi_id: str | None = None, hazard: str | None = None) -> dict[str, Any]:
    """Numbers and writing rules for one region's text; without aoi_id, the regions to write."""
    return await text_context(aoi_id, hazard)


async def tool_case_list(
    hazard: str | None = None, days: int = 30, limit: int = 20
) -> dict[str, Any]:
    """Verified events next to Limen's forecast and the DPC bulletin of the day before."""
    return await case_list(hazard, days, limit)


async def tool_case_check(istat_codes: str, hazard: str, when: str) -> dict[str, Any]:
    """The same comparison for one event not recorded yet; writes nothing."""
    return await case_check(istat_codes, hazard, when)


async def tool_event_record(
    admin_token: str,
    slug: str,
    hazard: str,
    event: dict[str, Any],
    sources: list[dict[str, Any]],
) -> dict[str, Any]:
    """Record a verified event; Limen computes the measure and the outcome (admin only)."""
    try:
        return await event_record(admin_token, slug, hazard, event, sources)
    except AdminAuthError as exc:
        log.warning("limen.mcp.event_record_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_bulletin_archive(
    admin_token: str, from_day: str | None = None, to_day: str | None = None
) -> dict[str, Any]:
    """Import the past DPC bulletins, each one once (admin only)."""
    try:
        return await bulletin_archive(admin_token, from_day, to_day)
    except AdminAuthError as exc:
        log.warning("limen.mcp.bulletin_archive_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_cycle_start(admin_token: str) -> dict[str, Any]:
    """Bring scores and forecasts up to date in the background (admin only)."""
    try:
        return await cycle_start(admin_token)
    except AdminAuthError as exc:
        log.warning("limen.mcp.cycle_start_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_satellite_images_start(
    admin_token: str, istat_code: str, hazard: str, when: str
) -> dict[str, Any]:
    """Ask for the Sentinel photos of a municipality around an event (admin only)."""
    try:
        return await satellite_images_start(istat_code, hazard, when, admin_token)
    except AdminAuthError as exc:
        log.warning("limen.mcp.satellite_images_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_satellite_start(
    admin_token: str, istat_code: str, hazard: str, when: str
) -> dict[str, Any]:
    """Analyse the satellite images of a municipality after a flood or wildfire (admin only)."""
    try:
        return await satellite_start(istat_code, hazard, when, admin_token)
    except AdminAuthError as exc:
        log.warning("limen.mcp.satellite_start_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_text_save(
    admin_token: str,
    aoi_id: str,
    hazard: str,
    livello: str,
    testo: str,
    testo_en: str = "",
    modello: str = "claude",
) -> dict[str, Any]:
    """Save one region's text if its numbers are in the data (admin only)."""
    try:
        return await text_save(admin_token, aoi_id, hazard, livello, testo, testo_en, modello)
    except AdminAuthError as exc:
        log.warning("limen.mcp.text_save_denied", reason=str(exc))
        return {"error": str(exc)}


async def tool_export(admin_token: str) -> dict[str, Any]:
    """Snapshot the data for the static site, without publishing it (admin only)."""
    try:
        return await export(admin_token)
    except AdminAuthError as exc:
        log.warning("limen.mcp.export_denied", reason=str(exc))
        return {"error": str(exc)}


#: Gli strumenti di sola lettura, nell'ordine in cui i client li vedono.
STRUMENTI_LETTURA: tuple[Callable[..., Awaitable[Any]], ...] = (
    tool_radar_rain_at,
    tool_radar_area_summary,
    tool_radar_storm_now,
    tool_radar_rain_ahead,
    tool_radar_official_alert,
    tool_radar_rarity,
    tool_radar_status,
    tool_landslide_zone_rain,
    tool_rain_before_landslides,
    tool_risk_summary,
    tool_top_risk_cells,
    tool_cell_breakdown,
    tool_recent_alerts,
    tool_hazards,
    tool_national_report,
    tool_multi_hazard_summary,
    tool_comune_risk,
    tool_top_comuni,
    tool_ems_attivazioni,
    tool_ems_registro_comuni,
    tool_situation,
    tool_cycle_status,
    tool_checks_status,
    tool_satellite_images_status,
    tool_satellite_status,
    tool_text_context,
    tool_case_list,
    tool_case_check,
)
#: I quattro strumenti del protocollo delle applicazioni di OpenDecision
#: (#768), con i nomi che OpenDecision chiama. Tutti in sola lettura:
#: ``on_decision`` restituisce il link all'oggetto e quello al suo CAP 1.2,
#: non invia e non scrive. Accesi con
#: ``OPENDECISION__MCP_TOOLS``.
STRUMENTI_OPENDECISION: tuple[Callable[..., Awaitable[Any]], ...] = (
    describe_application,
    gather_evidence,
    on_decision,
    report_outcome,
)
#: Gli strumenti admin (``MCP_ADMIN_TOKEN``, fail-closed): scrivono.
STRUMENTI_ADMIN: tuple[Callable[..., Awaitable[Any]], ...] = (
    tool_run_monitor,
    tool_build_report,
    tool_forecast_history,
    tool_cycle_start,
    tool_satellite_images_start,
    tool_satellite_start,
    tool_text_save,
    tool_export,
    tool_event_record,
    tool_bulletin_archive,
)


#: Tra le istruzioni di ``limen-ops`` e quelle dei dati aperti di limen-agents.
PONTE_DATI_APERTI = """Open-data tools (no `tool_` prefix: rain_at, storms_now, landslides_near,
earthquakes_near, fire_danger, fires_in_area, river_discharge,
flood_activations, flood_activation_summary, flood_water, ground_motion,
ground_motion_before, evidence, check_numbers) read the public sources
directly, through limen-agents. They are read-only and know nothing of
Limen's scores: for the assessment of a place use the `tool_*` tools above,
for what a source measured there use these. Their rules follow.
"""


def istruzioni(dati_aperti: bool) -> str:
    """Le istruzioni di ``limen-ops``: le sue, e con i dati aperti anche quelle di limen-agents.

    ``create_server`` usa ``instructions`` al posto delle sue: senza unirle
    il modello non leggerebbe le regole delle fonti (``ANSWER_RULES`` di ogni
    libreria e ``READING_RULES``).
    """
    if not dati_aperti:
        return SERVER_INSTRUCTIONS
    from limen_agents.mcp_server import default_instructions

    return "\n\n".join([SERVER_INSTRUCTIONS.rstrip(), PONTE_DATI_APERTI, default_instructions()])


def _build_server(*, dati_aperti: bool | None = None) -> Any:
    """``limen-ops`` su ``limen_agents.mcp_server.create_server`` (SDK MCP ufficiale).

    Gli strumenti di Limen con i nomi ``tool_*`` che i client conoscono (gli
    admin annotati ``WRITES``) e, con ``MCP__DATI_APERTI`` (default acceso),
    i quattordici strumenti di sola lettura di limen-agents sui dati aperti:
    il server apre allora i client delle librerie nel suo lifespan, pigri
    (nessuna connessione finché uno strumento non legge).
    """
    from limen_agents.mcp_server import WRITES, Tool, create_server

    from limen.config.settings import get_settings

    settings = get_settings()
    if dati_aperti is None:
        dati_aperti = settings.mcp.dati_aperti
    estensioni: list[Any] = []
    if settings.mcp.eventi:
        from limen.mcp.eventi import EventiLimen

        estensioni.append(EventiLimen())
        log.info("limen.mcp.eventi", identificatore=EventiLimen.identifier)
    log.info("limen.mcp.dati_aperti", acceso=dati_aperti)
    return create_server(
        name=SERVER_NAME,
        title="limen-ops",
        instructions=istruzioni(dati_aperti),
        evidence_tools=dati_aperti,
        extra_tools=[
            *(Tool(fn, name=fn.__name__) for fn in STRUMENTI_LETTURA),
            *(
                Tool(fn, name=fn.__name__)
                for fn in (STRUMENTI_OPENDECISION if settings.opendecision.mcp_tools else ())
            ),
            *(Tool(fn, name=fn.__name__, annotations=WRITES) for fn in STRUMENTI_ADMIN),
        ],
        extensions=estensioni,
    )


_LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})


def _sicurezza_trasporto(host: str) -> Any:
    """La protezione dal DNS rebinding, come la dava FastMCP.

    Su loopback l'SDK accetta solo ``Host`` e ``Origin`` locali (``None`` gli
    lascia questo default). Su un indirizzo pubblico (``0.0.0.0`` nel
    container) i client arrivano con il nome del servizio (``limen-mcp:8766``),
    che nessuna lista fissa conosce: la protezione dell'SDK resta spenta, come
    il controllo dell'``Host`` di FastMCP, e il confine è la rete (la porta
    pubblicata su 127.0.0.1 di default, ``LIMEN_MCP_BIND``). Il controllo
    dell'``Origin`` che FastMCP faceva comunque lo rifà :class:`_OriginLocale`.
    """
    if host in _LOOPBACK:
        return None
    from mcp.server.transport_security import TransportSecuritySettings

    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def _nome_host(valore: str) -> str:
    """``localhost:8766`` → ``localhost``; ``[::1]:8766`` → ``::1``."""
    if valore.startswith("["):
        return valore[1:].split("]", 1)[0]
    return valore.rsplit(":", 1)[0] if valore.count(":") == 1 else valore


class _OriginLocale:
    """Il controllo dell'``Origin`` di FastMCP su un indirizzo pubblico.

    Quando una richiesta arriva per un ``Host`` di loopback (il browser di chi
    sta sulla macchina, la porta pubblicata su 127.0.0.1), un ``Origin`` di un
    altro sito è rifiutato con 403: una pagina qualsiasi non può parlare al
    server dal browser. Con il nome del servizio (``limen-mcp:8766``) o senza
    ``Origin`` (ogni client MCP non browser) passa tutto, come prima.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            intestazioni = {
                k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]
            }
            origine = intestazioni.get("origin")
            if origine and _nome_host(intestazioni.get("host", "")) in _LOOPBACK:
                da = _nome_host(origine.split("://", 1)[-1])
                if da not in _LOOPBACK:
                    from starlette.responses import Response

                    await Response("Forbidden Origin", status_code=403)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def _app_http(mcp: Any, host: str) -> Any:
    """L'app Streamable HTTP su ``/mcp``, con le protezioni di :func:`_sicurezza_trasporto`."""
    app = mcp.streamable_http_app(host=host, transport_security=_sicurezza_trasporto(host))
    return app if host in _LOOPBACK else _OriginLocale(app)


async def run_mcp_server(*, transport: str = "stdio") -> int:
    """Start the server with the shared asyncpg pool for the process lifetime."""
    try:
        mcp = _build_server()
    except ImportError as exc:
        log.warning("limen.mcp.sdk_missing", error=str(exc))
        return 1
    log.info("limen.mcp.starting", transport=transport, server=SERVER_NAME)
    async with lifespan_pool():
        if transport == "stdio":
            await mcp.run_stdio_async()
        elif transport == "http":
            host = os.getenv("LIMEN_MCP_HTTP_HOST", "0.0.0.0")
            port = int(os.getenv("LIMEN_MCP_HTTP_PORT", "8766"))
            import uvicorn

            config = uvicorn.Config(
                _app_http(mcp, host), host=host, port=port, log_level=mcp.settings.log_level.lower()
            )
            await uvicorn.Server(config).serve()
        else:
            log.error("limen.mcp.bad_transport", transport=transport)
            return 2
    return 0
