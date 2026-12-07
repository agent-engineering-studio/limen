"""``limen weather-skill`` — quanto bene ogni modello prevede la pioggia (#827).

Per ogni modello di ``config/weather_skill.yaml`` e ogni anticipo (+24, +48,
+72 h), la pioggia di 24 ore prevista contro quella caduta:

* **previsioni**: dall'archivio delle corse (``limen weather-archive``, su
  disco, tutto il reticolo) e, dove l'archivio non le ha, dall'API pubblica
  delle corse passate per un campione fisso di nodi (cento per richiesta,
  quota condivisa con GloFAS: un 429 ferma le richieste e si misura quello
  che c'è);
* **verità**: le cumulate DPC «Merging» dell'archivio locale
  (``RADAR_ARCHIVE__CARTELLA``) con i controlli di qualità dell'alluvione, e,
  dove mancano, ERA5 dall'archivio Open-Meteo configurato, etichettata
  ``era5`` e mai mescolata al «Merging».

**Misura soltanto**: nessuna scrittura su database, punteggi o allerte. Scrive
in ``LIMEN_REPORTS_DIR`` ``weather_skill_<ora>.md`` (con la provenienza, per
``limen archivia-report``) e ``.metriche.json``.

Variabili:

* ``LIMEN_WEATHER_SKILL_START`` / ``_END`` — i giorni delle finestre (date
  AAAA-MM-GG, inclusi; default: da 35 a 2 giorni fa);
* ``LIMEN_WEATHER_SKILL_REFERENCE`` — ``auto`` (default: «Merging», ERA5 dove
  manca se ``reference.era5_fallback``), ``merging``, ``era5``;
* ``LIMEN_WEATHER_SKILL_FORECASTS`` — ``both`` (default), ``archive``,
  ``previous-runs``;
* ``LIMEN_WEATHER_SKILL_API_NODES`` — i nodi chiesti all'API (default
  ``sampling.api_nodes``);
* ``LIMEN_WEATHER_SKILL_CONFIG`` — un altro YAML del protocollo (solo a mano).

Esce con 0 (misurato), 3 (nessuna coppia: niente da leggere), 2 (configurazione).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from limen.cli import provenienza
from limen.config.settings import get_settings
from limen.core import weather_skill as ws
from limen.core.logging import get_logger
from limen.integrations.dpc.skill_reference import QualityCounts, merging_windows
from limen.integrations.openmeteo import run_archive
from limen.integrations.openmeteo.previous_runs import hourly_by_lead

log = get_logger(__name__)

REFERENCE_MODES = ("auto", "merging", "era5")
FORECAST_MODES = ("both", "archive", "previous-runs")

Key = tuple[str, int, ws.Node, datetime]


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


def window_ends(start: date, end: date, hours_utc: Sequence[int]) -> list[datetime]:
    out: list[datetime] = []
    d = start
    while d <= end:
        out += [datetime(d.year, d.month, d.day, h, tzinfo=UTC) for h in sorted(hours_utc)]
        d += timedelta(days=1)
    return out


def window_hours(end: datetime) -> list[datetime]:
    """Le ore ``(end - 24 h, end]``: Open-Meteo e il «Merging» danno la pioggia
    dell'ora che finisce al timestamp."""
    return [end - timedelta(hours=k) for k in range(ws.WINDOW_HOURS - 1, -1, -1)]


# ---------------------------------------------------------------------------
# Previsioni
# ---------------------------------------------------------------------------
@dataclass
class Forecasts:
    values: dict[Key, tuple[float, ws.ForecastSource]] = field(default_factory=dict)
    archive_models: list[str] = field(default_factory=list)
    api_calls: int = 0
    api_degraded_batches: int = 0
    api_quota_exhausted: bool = False


def from_archive(
    root: Path,
    models: Sequence[str],
    leads: Sequence[int],
    ends: Sequence[datetime],
    into: Forecasts,
) -> None:
    """Le finestre che le corse archiviate coprono per intero."""
    cache: dict[tuple[str, datetime], run_archive.ArchivedRun | None] = {}
    for model in models:
        if not (root / model).is_dir():
            continue
        into.archive_models.append(model)
        for lead in leads:
            for end in ends:
                run = end - timedelta(hours=lead)
                if (model, run) not in cache:
                    cache[(model, run)] = run_archive.read_run(root, model, run)
                archived = cache[(model, run)]
                if archived is None:
                    continue
                first = datetime.fromisoformat(archived.start).replace(tzinfo=UTC)
                hours = window_hours(end)
                idx = [int((h - first).total_seconds() // 3600) for h in hours]
                for key, series in archived.nodes.items():
                    if idx[0] < 0 or idx[-1] >= len(series):
                        continue
                    v = ws.window_sum(
                        {h: series[i] for h, i in zip(hours, idx, strict=True)}, hours
                    )
                    if v is None:
                        continue
                    lon, lat = (float(x) for x in key.split(","))
                    into.values[(model, lead, (lon, lat), end)] = (v, "archive")


async def from_previous_runs(
    nodes: list[ws.Node],
    models: tuple[str, ...],
    leads: tuple[int, ...],
    ends: Sequence[datetime],
    batch_size: int,
    into: Forecasts,
) -> None:
    """Le finestre che l'archivio non ha, per i nodi del campione."""
    if not nodes or not ends:
        return
    got = await hourly_by_lead(
        nodes,
        start=(min(ends) - timedelta(days=1)).date(),
        end=max(ends).date(),
        models=models,
        leads=leads,
        batch_size=batch_size,
    )
    into.api_calls += got.calls
    into.api_degraded_batches += got.degraded_batches
    into.api_quota_exhausted = into.api_quota_exhausted or got.quota_exhausted
    for (model, lead), per_node in got.series.items():
        for node, hourly in per_node.items():
            for end in ends:
                key = (model, lead, node, end)
                if key in into.values:
                    continue
                v = ws.window_sum(hourly, window_hours(end))
                if v is not None:
                    into.values[key] = (v, "previous_runs")


# ---------------------------------------------------------------------------
# Verità
# ---------------------------------------------------------------------------
@dataclass
class Truth:
    merging: dict[tuple[ws.Node, datetime], float] = field(default_factory=dict)
    era5: dict[tuple[ws.Node, datetime], float] = field(default_factory=dict)
    quality: QualityCounts | None = None
    era5_nodes: int = 0


def merging_truth(
    folder: Path, nodes: list[ws.Node], ends: list[datetime], cfg: ws.SkillConfig, into: Truth
) -> None:
    from limen.integrations.dpc.merging_archive import MergingArchive

    r = cfg.reference
    sums, into.quality = merging_windows(
        MergingArchive(folder).leggi,
        nodes,
        ends,
        hours=ws.WINDOW_HOURS,
        max_step=r.max_step_mm,
        half_deg=r.box_half_deg,
        min_valid_share=r.min_valid_share,
    )
    for end, values in sums.items():
        for node, v in zip(nodes, values, strict=True):
            if v is not None:
                into.merging[(node, end)] = v


async def era5_truth(
    nodes: list[ws.Node], ends: list[datetime], batch_size: int, into: Truth
) -> None:
    from limen.cli.weather_equivalence import OpenMeteoEndpoint
    from limen.integrations.openmeteo.client import archive_url

    if not nodes or not ends:
        return
    source = OpenMeteoEndpoint(
        "era5", archive_url(), "era5", fire_weather=False, batch_size=batch_size
    )
    first = min(ends) - timedelta(hours=ws.WINDOW_HOURS)
    raw = await source.hourly(nodes, first, max(ends))
    into.era5_nodes = len(nodes)
    for node, samples in zip(nodes, raw, strict=True):
        hourly: dict[datetime, float | None] = {s.timestamp: s.precipitation_mm for s in samples}
        for end in ends:
            v = ws.window_sum(hourly, window_hours(end))
            if v is not None:
                into.era5[(node, end)] = v


def pairs_from(forecasts: Forecasts, truth: Truth, mode: str, cfg: ws.SkillConfig) -> list[ws.Pair]:
    """Le coppie: la verità «Merging» dove c'è, ERA5 dove manca (o sempre, con ``era5``)."""
    out: list[ws.Pair] = []
    for (model, lead, node, end), (value, source) in forecasts.values.items():
        reference: ws.Reference
        if mode != "era5" and (node, end) in truth.merging:
            reference, observed = "merging", truth.merging[(node, end)]
        elif mode != "merging" and (node, end) in truth.era5:
            reference, observed = "era5", truth.era5[(node, end)]
        else:
            continue
        out.append(
            ws.Pair(
                model=model,
                lead_hours=lead,
                node=node,
                valid_end=end,
                forecast_mm=value,
                observed_mm=observed,
                reference=reference,
                source=source,
                region=ws.region_of(node, cfg.regions),
                season=ws.season(end),
            )
        )
    return out


# ---------------------------------------------------------------------------
# Comando
# ---------------------------------------------------------------------------
def _env_date(name: str, default: date) -> date:
    raw = os.getenv(name, "").strip()
    return date.fromisoformat(raw) if raw else default


def _env_choice(name: str, choices: Sequence[str]) -> str | None:
    raw = os.getenv(name, "").strip() or choices[0]
    return raw if raw in choices else None


async def run(now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    raw_path = os.getenv("LIMEN_WEATHER_SKILL_CONFIG", "").strip()
    config_path = Path(raw_path) if raw_path else None
    try:
        cfg = ws.load_config(config_path)
        start = _env_date("LIMEN_WEATHER_SKILL_START", now.date() - timedelta(days=35))
        end = _env_date("LIMEN_WEATHER_SKILL_END", now.date() - timedelta(days=2))
        api_raw = os.getenv("LIMEN_WEATHER_SKILL_API_NODES", "").strip()
        api_nodes = int(api_raw) if api_raw else cfg.sampling.api_nodes
    except ValueError as exc:
        log.error("weather_skill.not_runnable", reason=str(exc)[:500])
        return 2
    reference_mode = _env_choice("LIMEN_WEATHER_SKILL_REFERENCE", REFERENCE_MODES)
    forecast_mode = _env_choice("LIMEN_WEATHER_SKILL_FORECASTS", FORECAST_MODES)
    if reference_mode is None or forecast_mode is None or start > end or api_nodes < 0:
        log.error("weather_skill.not_runnable", reason="variabili fuori dai valori ammessi")
        return 2
    if reference_mode == "auto" and not cfg.reference.era5_fallback:
        reference_mode = "merging"

    # Il «Merging» dell'ultima ora non è ancora pubblicato con certezza.
    ends = [
        t for t in window_ends(start, end, cfg.valid_hours_utc) if t <= now - timedelta(hours=3)
    ]
    leads = tuple(sorted(cfg.leads_hours))
    s = cfg.sampling
    grid = run_archive.grid_nodes()
    sample = ws_sample(grid, api_nodes, s.seed)

    forecasts = Forecasts()
    root = run_archive.archive_root()
    if forecast_mode in ("both", "archive"):
        from_archive(root, cfg.models, leads, ends, forecasts)
    if forecast_mode in ("both", "previous-runs"):
        await from_previous_runs(sample, cfg.models, leads, ends, s.batch_size, forecasts)

    truth = Truth()
    wanted = sorted({k[2] for k in forecasts.values})
    radar = get_settings().radar_archive
    if reference_mode != "era5" and radar.attivo and wanted:
        merging_truth(Path(radar.cartella), wanted, ends, cfg, truth)
    if reference_mode != "merging" and wanted:
        lacking = (
            wanted
            if reference_mode == "era5"
            else sorted({k[2] for k in forecasts.values if (k[2], k[3]) not in truth.merging})
        )
        await era5_truth(ws_sample(lacking, s.era5_nodes, s.seed), ends, s.batch_size, truth)

    pairs = pairs_from(forecasts, truth, reference_mode, cfg)
    raw_cfg = ws.config_text(config_path)
    header: dict[str, Any] = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "valid_hours_utc": list(cfg.valid_hours_utc),
        "leads_hours": list(leads),
        "windows": len(ends),
        "reference_mode": reference_mode,
        "forecast_mode": forecast_mode,
        "radar_archive": radar.cartella or None,
        "reference_quality": truth.quality.as_dict() if truth.quality else None,
        "era5_nodes": truth.era5_nodes,
        "run_archive": str(root),
        "archive_models": forecasts.archive_models,
        "api_nodes": len(sample) if forecast_mode != "archive" else 0,
        "api_calls": forecasts.api_calls,
        "api_degraded_batches": forecasts.api_degraded_batches,
        "api_quota_exhausted": forecasts.api_quota_exhausted,
        "forecast_windows": len(forecasts.values),
        "thresholds_mm": cfg.thresholds_mm,
        "config_sha256": hashlib.sha256(raw_cfg.encode("utf-8")).hexdigest(),
    }
    doc = ws.summarize(pairs, cfg, header=header)
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"weather_skill_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", ws.report_markdown(doc))
    log.info(
        "weather_skill.done",
        report=str(report),
        pairs=len(pairs),
        windows=len(ends),
        api_calls=forecasts.api_calls,
        quota_exhausted=forecasts.api_quota_exhausted,
    )
    return 0 if pairs else 3


def ws_sample(nodes: Sequence[ws.Node], n: int, seed: int) -> list[ws.Node]:
    from limen.core.weather_equivalence import sample_nodes

    return sample_nodes(nodes, n, seed) if n > 0 else []
