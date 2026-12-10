"""``limen weather-equivalence`` — due fonti meteo sugli stessi nodi e ore (#860).

Il cancello scientifico prima di migrare il meteo (#850): misura quanto due
fonti differiscono su ciò che i motori leggono, e quante celle cambierebbero
classe. Tre confronti (``--compare``):

* ``public-instance``  — A: API pubblica, B: istanza propria, stesso modello
  (``--endpoint forecast`` o ``archive``);
* ``instance-archive`` — A: l'archivio delle corse (``limen weather-archive``),
  B: l'istanza propria con ``run=`` sulla stessa corsa: la riproduzione senza
  rete è fedele a ciò che l'istanza serviva?
* ``instance-cds``     — A: ERA5 per punto dal CDS, B: l'archivio ``era5``
  dell'istanza propria (serve ``COPERNICUS__CDS_KEY`` o ``__EWDS_KEY``).

Con ``--aoi`` legge in sola lettura il terreno delle celle di quei nodi e
calcola l'effetto a valle con i motori puri (V1 deterministici). Senza,
solo le metriche meteo.

**Misura soltanto**: nessuna scrittura su ``risk_assessments``, nessuna
allerta, nessun profilo commutato. Le uniche scritture sono il report in
``LIMEN_REPORTS_DIR``: ``weather_equivalence_<confronto>_<ora>.md`` (con la
provenienza, per ``limen archive-report``) e ``.metriche.json``.

Il tetto dell'API pubblica (10.000 chiamate al giorno): un nodo costa
un'ora di dati, cento nodi una chiamata; il campione di default è piccolo
(``sampling.nodes`` nello YAML) e oltre ``sampling.max_public_nodes`` il
confronto pubblico non parte.

Esce con 0 (GO), 1 (NO-GO), 3 (INCONCLUSIVE), 2 (configurazione).
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol

import httpx
from tenacity import RetryError

from limen.cli import provenienza
from limen.config.settings import get_settings
from limen.core import weather_equivalence as we
from limen.core.logging import get_logger
from limen.core.models.hazard import HazardType
from limen.core.models.risk import CellFeatureBundle, FireWeatherState, StaticFactors
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo import run_archive
from limen.integrations.openmeteo.client import _parse_hourly, timed_get
from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample
from limen.integrations.openmeteo.profile import (
    AUTONOMOUS_MODEL,
    PUBLIC_URLS,
    instance_urls,
    is_public_url,
    operational_model,
    resolve,
)

log = get_logger(__name__)

Compare = Literal["public-instance", "instance-archive", "instance-cds"]
COMPARES: tuple[Compare, ...] = ("public-instance", "instance-archive", "instance-cds")

_FIRE_VARIABLES = ("temperature_2m", "relative_humidity_2m", "wind_speed_10m")

_DEGRADATION_EXC: tuple[type[BaseException], ...] = (
    httpx.HTTPError,
    RetryError,
    TimeoutError,
    OSError,
    ValueError,
)


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


@dataclass(frozen=True, slots=True)
class Options:
    compare: Compare
    aoi: str | None
    nodes: int | None
    endpoint: Literal["forecast", "archive"]


def options(
    env: Mapping[str, str],
    *,
    compare: str | None,
    aoi: str | None,
    nodes: int | None,
    endpoint: str | None,
) -> Options | str:
    """Pure: le scelte della riga di comando, e dove mancano le ``LIMEN_WEATHER_EQUIVALENCE_*``.

    Il laboratorio passa le scelte come variabili (lo spazio tipizzato di
    ``config/lab_spazio.yaml``); a mano vincono le opzioni. Un testo è l'errore."""
    grezzo = compare or env.get("LIMEN_WEATHER_EQUIVALENCE_COMPARE", "").strip()
    scelto = next((c for c in COMPARES if c == grezzo), None)
    if scelto is None:
        return f"serve --compare (o LIMEN_WEATHER_EQUIVALENCE_COMPARE) fra {', '.join(COMPARES)}"
    grezza = endpoint or env.get("LIMEN_WEATHER_EQUIVALENCE_ENDPOINT", "").strip() or "forecast"
    fine: Literal["forecast", "archive"]
    if grezza == "forecast":
        fine = "forecast"
    elif grezza == "archive":
        fine = "archive"
    else:
        return f"endpoint non ammesso: {grezza}"
    nodi_env = env.get("LIMEN_WEATHER_EQUIVALENCE_NODES", "").strip()
    try:
        nodi = nodes if nodes is not None else (int(nodi_env) if nodi_env else None)
    except ValueError:
        return f"LIMEN_WEATHER_EQUIVALENCE_NODES non è un intero: {nodi_env}"
    regione = aoi or env.get("LIMEN_WEATHER_EQUIVALENCE_AOI", "").strip() or None
    return Options(scelto, regione, nodi, fine)


def lab_exit(code: int, env: Mapping[str, str]) -> int:
    """Con ``LIMEN_WEATHER_EQUIVALENCE_EXIT=report`` un verdetto scritto esce con 0.

    Nel laboratorio NO-GO (1) e INCONCLUSIVE (3) sono esiti nelle metriche,
    non corse fallite; un errore di configurazione (2) resta un errore. Vale
    solo per la corsa del laboratorio (tutto dall'ambiente, senza ``--compare``):
    a mano i codici restano 0/1/3, anche con la variabile esportata nella shell."""
    if env.get("LIMEN_WEATHER_EQUIVALENCE_EXIT", "").strip() == "report" and code in (1, 3):
        return 0
    return code


# ---------------------------------------------------------------------------
# Fonti
# ---------------------------------------------------------------------------
class HourlySource(Protocol):
    """Una fonte del confronto: una serie oraria per nodo, nello stesso ordine.

    Un nodo senza risposta torna con la serie vuota, mai con degli zeri.
    """

    label: str

    def provenance(self) -> dict[str, Any]: ...

    async def hourly(
        self, nodes: list[we.Node], start: datetime, end: datetime
    ) -> list[list[WeatherSample]]: ...


@dataclass
class OpenMeteoEndpoint:
    """Un endpoint Open-Meteo con URL esplicito: pubblico o istanza propria."""

    label: str
    url: str
    model: str | None
    fire_weather: bool = True
    run: datetime | None = None
    batch_size: int = 100
    client: httpx.AsyncClient | None = None

    def provenance(self) -> dict[str, Any]:
        return {
            "provider": "open-meteo",
            "self_hosted": not is_public_url(self.url),
            "endpoint": self.url.rstrip("/").rsplit("/", 1)[-1],
            "model": self.model or "best_match",
            "run": None if self.run is None else self.run.isoformat(),
        }

    def _params(self, start: datetime, end: datetime) -> dict[str, Any]:
        variables = ("precipitation", *_FIRE_VARIABLES) if self.fire_weather else ("precipitation",)
        params: dict[str, Any] = {"hourly": ",".join(variables), "timezone": "UTC"}
        if self.model:
            params["models"] = self.model
        if self.run is not None:
            hours = int((end - start).total_seconds() // 3600) + 1
            params |= {
                "run": self.run.astimezone(UTC).strftime("%Y-%m-%dT%H:%M"),
                "forecast_hours": str(hours),
                "cell_selection": "nearest",
            }
        else:
            params |= {"start_date": start.date().isoformat(), "end_date": end.date().isoformat()}
        return params

    async def hourly(
        self, nodes: list[we.Node], start: datetime, end: datetime
    ) -> list[list[WeatherSample]]:
        http = self.client if self.client is not None else await SharedHttpClient.get()
        base = self._params(start, end)
        out: list[list[WeatherSample]] = []
        for i in range(0, len(nodes), self.batch_size):
            batch = nodes[i : i + self.batch_size]
            params = {
                **base,
                "latitude": ",".join(f"{lat:.4f}" for _, lat in batch),
                "longitude": ",".join(f"{lon:.4f}" for lon, _ in batch),
            }
            try:
                resp = await timed_get(
                    self.url, client=http, params=params, call="weather_equivalence"
                )
                payload = resp.json()
            except _DEGRADATION_EXC as exc:
                log.warning(
                    "integration.degraded",
                    label="weather_equivalence",
                    source=self.label,
                    error=str(exc)[:300],
                    error_type=type(exc).__name__,
                )
                out.extend([] for _ in batch)
                continue
            points = payload if isinstance(payload, list) else [payload]
            if resp.status_code >= 400 or len(points) != len(batch):
                log.warning(
                    "integration.degraded",
                    label="weather_equivalence",
                    source=self.label,
                    status=resp.status_code,
                    reason=str(points[0].get("reason", ""))[:300]
                    if points and isinstance(points[0], dict)
                    else "",
                )
                out.extend([] for _ in batch)
                continue
            out.extend(_parse_hourly(p) if isinstance(p, dict) else [] for p in points)
        return out


@dataclass
class RunArchiveSource:
    """Una corsa dell'archivio su disco (#855): solo pioggia, nessuna rete."""

    label: str
    archived: run_archive.ArchivedRun

    def provenance(self) -> dict[str, Any]:
        return {
            "provider": "limen-run-archive",
            "model": self.archived.model,
            "run": self.archived.run.isoformat(),
            "first_retrieved_at": (self.archived.retrievals or [{}])[0].get("retrieved_at"),
        }

    def hours(self) -> list[datetime]:
        first = datetime.fromisoformat(self.archived.start).replace(tzinfo=UTC)
        length = max((len(v) for v in self.archived.nodes.values()), default=0)
        return [first + timedelta(hours=h) for h in range(length)]

    async def hourly(
        self, nodes: list[we.Node], start: datetime, end: datetime
    ) -> list[list[WeatherSample]]:
        hours = self.hours()
        out: list[list[WeatherSample]] = []
        for node in nodes:
            values = self.archived.nodes.get(run_archive.node_key(node)) or []
            out.append(
                [
                    WeatherSample(timestamp=t, precipitation_mm=v)
                    for t, v in zip(hours, values, strict=False)
                    if start <= t <= end
                ]
            )
        return out


@dataclass
class CdsEra5Source:
    """ERA5 oraria per punto dal CDS (#856): solo pioggia."""

    label: str
    folder: str
    url: str
    key: str

    def provenance(self) -> dict[str, Any]:
        return {"provider": "copernicus-cds", "dataset": "reanalysis-era5-single-levels-timeseries"}

    async def hourly(
        self, nodes: list[we.Node], start: datetime, end: datetime
    ) -> list[list[WeatherSample]]:
        from limen.integrations.copernicus.cds_reanalysis import CdsEra5PointClient

        client = CdsEra5PointClient(self.folder, url=self.url, key=self.key)
        return await client.get_rainfall_grid(nodes=nodes, window_start=start, window_end=end)


# ---------------------------------------------------------------------------
# Misura
# ---------------------------------------------------------------------------
def hour_range(start: datetime, end: datetime) -> list[datetime]:
    first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    n = int((end - first).total_seconds() // 3600) + 1
    return [first + timedelta(hours=h) for h in range(max(n, 0))]


def fire_state(
    samples: Sequence[WeatherSample],
    node: we.Node,
    until: datetime,
    thresholds: WildfireThresholds,
) -> FireWeatherState | None:
    """La catena FWI del nodo camminata dal seme fino al giorno di ``until``.

    Dal seme per entrambe le fonti: la differenza fra le due catene è solo il
    meteo. Su pochi giorni la catena è nello spin-up, uguale per le due.
    """
    from limen.cli.backtest_wildfire import replay_chain

    kept = [s for s in samples if s.timestamp <= until]
    if not kept:
        return None
    snapshot = MeteoSnapshot(
        centroid_lon=node[0],
        centroid_lat=node[1],
        window_start=kept[0].timestamp,
        window_end=until,
        samples=kept,
    )
    first = kept[0].timestamp.date()
    days = [first + timedelta(days=d) for d in range((until.date() - first).days + 1)]
    chain = replay_chain(snapshot=snapshot, days=days, thresholds=thresholds)
    return chain[max(chain)] if chain else None


def downstream(
    *,
    aoi_id: str,
    nodes: Sequence[we.Node],
    cells: dict[we.Node, list[StaticFactors]],
    raw_a: Sequence[Sequence[WeatherSample]],
    raw_b: Sequence[Sequence[WeatherSample]],
    aligned_a: Sequence[we.Aligned],
    aligned_b: Sequence[we.Aligned],
    hours: Sequence[datetime],
    valuation: int,
    config: we.EquivalenceConfig,
    wildfire: WildfireThresholds,
    engines: dict[HazardType, ScoringEngine[Any]],
) -> list[we.ClassChange]:
    """La quota di celle che cambia classe, per pericolo, con i motori puri."""
    fire = all(a.has_fire_weather for a in aligned_a) and all(b.has_fire_weather for b in aligned_b)
    pairs: list[tuple[CellFeatureBundle, CellFeatureBundle]] = []
    for i, node in enumerate(nodes):
        statics = cells.get(node) or []
        if not statics:
            continue
        fw_a = fw_b = None
        if fire:
            fw_a = fire_state(raw_a[i], node, hours[valuation], wildfire)
            fw_b = fire_state(raw_b[i], node, hours[valuation], wildfire)
        dyn_a = we.build_dynamic(
            aligned_a[i], hours, valuation=valuation, windows=config.windows, fire_weather=fw_a
        )
        dyn_b = we.build_dynamic(
            aligned_b[i], hours, valuation=valuation, windows=config.windows, fire_weather=fw_b
        )
        for sf in statics:
            pairs.append(
                (
                    CellFeatureBundle(aoi_id=aoi_id, cell_id=sf.cell_id, static=sf, dynamic=dyn_a),
                    CellFeatureBundle(aoi_id=aoi_id, cell_id=sf.cell_id, static=sf, dynamic=dyn_b),
                )
            )
    return [
        we.class_changes(hazard, engine, pairs)
        for hazard, engine in engines.items()
        if hazard is not HazardType.WILDFIRE or fire
    ]


async def measure(
    *,
    source_a: HourlySource,
    source_b: HourlySource,
    nodes: list[we.Node],
    hours: list[datetime],
    valuation: int,
    config: we.EquivalenceConfig,
    wildfire: WildfireThresholds,
    aoi_id: str | None = None,
    cells: dict[we.Node, list[StaticFactors]] | None = None,
    engines: dict[HazardType, ScoringEngine[Any]] | None = None,
) -> tuple[dict[str, we.VariableMetrics], list[we.ClassChange], we.Verdict]:
    """Le due fonti, le metriche, l'effetto a valle e il verdetto. Niente scritture."""
    raw_a = await source_a.hourly(nodes, hours[0], hours[-1])
    raw_b = await source_b.hourly(nodes, hours[0], hours[-1])
    aligned_a = [we.align(s, hours) for s in raw_a]
    aligned_b = [we.align(s, hours) for s in raw_b]
    noon = wildfire.fwi.ora_osservazione_utc
    metrics = we.compare(aligned_a, aligned_b, hours, config, noon_hour=noon)
    changes: list[we.ClassChange] = []
    if aoi_id is not None and cells and engines:
        changes = downstream(
            aoi_id=aoi_id,
            nodes=nodes,
            cells=cells,
            raw_a=raw_a,
            raw_b=raw_b,
            aligned_a=aligned_a,
            aligned_b=aligned_b,
            hours=hours,
            valuation=valuation,
            config=config,
            wildfire=wildfire,
            engines=engines,
        )
    return metrics, changes, we.evaluate(metrics, changes, config)


def production_engines() -> dict[HazardType, ScoringEngine[Any]]:
    """I motori V1 della produzione, dal registro: gli stessi dello sweep."""
    from limen.config.settings import ScoringEngineKind
    from limen.core.scoring.registry import resolve as resolve_engine

    return {
        h: resolve_engine(h, ScoringEngineKind.DETERMINISTIC)
        for h in (HazardType.LANDSLIDE, HazardType.FLOOD, HazardType.WILDFIRE)
    }


# ---------------------------------------------------------------------------
# Comando
# ---------------------------------------------------------------------------
def _instance_url(base_url: str | None, endpoint: Literal["forecast", "archive"]) -> str | None:
    """L'URL dell'istanza propria: ``--instance-url``, ``OPENMETEO__INSTANCE_URL``,
    o l'URL configurato se non è pubblico. ``None`` se non c'è un'istanza."""
    om = get_settings().openmeteo
    base = base_url or om.instance_url
    if base:
        return instance_urls(base)[endpoint]
    configured = resolve(om).urls[endpoint]
    return None if is_public_url(configured) else configured


def latest_run(root: Path, model: str) -> datetime | None:
    """L'ultima corsa archiviata di ``model``."""
    files = sorted((root / model).glob("*/*/*/*Z.json.gz"))
    if not files:
        return None
    f = files[-1]
    y, m, d = (int(p) for p in f.parts[-4:-1])
    hhmm = f.name.split("Z", 1)[0]
    return datetime(y, m, d, int(hhmm[:2]), int(hhmm[2:]), tzinfo=UTC)


def _parse_time(value: str) -> datetime:
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Plan:
    source_a: HourlySource
    source_b: HourlySource
    hours: list[datetime]
    valuation: int
    candidates: list[we.Node] | None = None


def plan(
    compare: Compare,
    *,
    config: we.EquivalenceConfig,
    instance_url: str | None,
    endpoint: Literal["forecast", "archive"],
    model: str | None,
    run_time: str | None,
    start: str | None,
    end: str | None,
    now: datetime,
) -> Plan | str:
    """Le due fonti e la finestra; una stringa è il motivo per cui non si può."""
    w = config.windows
    batch = config.sampling.batch_size
    om = get_settings().openmeteo
    archive_end = datetime.combine(
        now.date() - timedelta(days=w.archive_lag_days), datetime.min.time(), UTC
    ) + timedelta(hours=23)
    t_end = _parse_time(end) if end else archive_end
    t_start = (
        _parse_time(start)
        if start
        else t_end - timedelta(days=w.archive_days) + (timedelta(hours=1))
    )

    if compare == "public-instance":
        url_b = _instance_url(instance_url, endpoint)
        if url_b is None:
            return (
                "serve --instance-url o OPENMETEO__INSTANCE_URL: l'istanza propria da confrontare"
            )
        chosen = model or (
            (operational_model(om) or AUTONOMOUS_MODEL) if endpoint == "forecast" else "era5"
        )
        a = OpenMeteoEndpoint("public", PUBLIC_URLS[endpoint], chosen, batch_size=batch)
        b = OpenMeteoEndpoint("instance", url_b, chosen, batch_size=batch)
        if endpoint == "forecast":
            current = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
            hours = hour_range(
                current - timedelta(days=w.lookback_days),
                current + timedelta(hours=w.horizon_hours),
            )
            return Plan(a, b, hours, we.valuation_index(len(hours), w.horizon_hours))
        hours = hour_range(t_start, t_end)
        return Plan(a, b, hours, we.valuation_index(len(hours), 0))

    if compare == "instance-archive":
        url_b = _instance_url(instance_url, "forecast")
        if url_b is None:
            return "serve --instance-url o OPENMETEO__INSTANCE_URL: le corse le serve l'istanza"
        chosen = model or om.run_archive_models.split(",")[0].strip()
        root = run_archive.archive_root()
        run = _parse_time(run_time) if run_time else latest_run(root, chosen)
        archived = run_archive.read_run(root, chosen, run) if run else None
        if archived is None:
            return f"nessuna corsa archiviata di {chosen} in {root}"
        a_src = RunArchiveSource("run-archive", archived)
        hours = a_src.hours()
        if not hours:
            return "la corsa archiviata è vuota"
        b = OpenMeteoEndpoint(
            "instance", url_b, chosen, fire_weather=False, run=archived.run, batch_size=batch
        )
        candidates = [(float(k.split(",")[0]), float(k.split(",")[1])) for k in archived.nodes]
        return Plan(a_src, b, hours, we.valuation_index(len(hours), 0), candidates)

    url_b = _instance_url(instance_url, "archive")
    if url_b is None:
        return "serve --instance-url o OPENMETEO__INSTANCE_URL: l'archivio dell'istanza"
    cop = get_settings().copernicus
    key = cop.cds_secret
    if key is None:
        return "serve COPERNICUS__CDS_KEY (o __EWDS_KEY) per la serie ERA5 del CDS"
    a_cds = CdsEra5Source("cds-era5", cop.cds_folder, cop.cds_url, key)
    b = OpenMeteoEndpoint("instance", url_b, model or "era5", fire_weather=False, batch_size=batch)
    hours = hour_range(t_start, t_end)
    return Plan(a_cds, b, hours, we.valuation_index(len(hours), 0))


async def _aoi_cells(aoi_id: str) -> list[tuple[StaticFactors, float, float]]:
    """Il terreno delle celle dell'AOI, in sola lettura."""
    from limen.data.db import lifespan_pool
    from limen.data.repos.cell_static_factors_repo import fattori_aoi

    async with lifespan_pool():
        return await fattori_aoi(aoi_id)


async def run(
    *,
    compare: Compare,
    aoi: str | None = None,
    nodes: int | None = None,
    instance_url: str | None = None,
    endpoint: Literal["forecast", "archive"] = "forecast",
    model: str | None = None,
    run_time: str | None = None,
    start: str | None = None,
    end: str | None = None,
    config_path: Path | None = None,
    now: datetime | None = None,
) -> int:
    now = now or datetime.now(UTC)
    config = we.load_config(config_path)
    config_sha = hashlib.sha256(we.config_text(config_path).encode("utf-8")).hexdigest()
    p = plan(
        compare,
        config=config,
        instance_url=instance_url,
        endpoint=endpoint,
        model=model,
        run_time=run_time,
        start=start,
        end=end,
        now=now,
    )
    if isinstance(p, str):
        log.error("weather_equivalence.not_runnable", reason=p)
        return 2
    wildfire = load_hazard_thresholds(HazardType.WILDFIRE)
    assert isinstance(wildfire, WildfireThresholds)

    s = config.sampling
    aoi_cells = await _aoi_cells(aoi) if aoi else []
    if aoi and not aoi_cells:
        log.error("weather_equivalence.not_runnable", reason=f"nessuna cella per l'AOI {aoi}")
        return 2
    candidates: list[we.Node] = (
        [we.snap(lon, lat) for _, lon, lat in aoi_cells] if aoi_cells else run_archive.grid_nodes()
    )
    if p.candidates is not None:
        allowed = set(p.candidates)
        candidates = [c for c in candidates if c in allowed]
    picked = we.sample_nodes(candidates, nodes or s.nodes, s.seed)
    if not picked:
        log.error("weather_equivalence.not_runnable", reason="nessun nodo in comune")
        return 2
    if compare == "public-instance" and len(picked) > s.max_public_nodes:
        log.error(
            "weather_equivalence.not_runnable",
            reason=f"{len(picked)} nodi oltre sampling.max_public_nodes ({s.max_public_nodes})",
        )
        return 2

    cells = (
        we.cells_by_node(aoi_cells, picked, max_per_node=s.max_cells_per_node, seed=s.seed)
        if aoi_cells
        else None
    )
    metrics, changes, verdict = await measure(
        source_a=p.source_a,
        source_b=p.source_b,
        nodes=picked,
        hours=p.hours,
        valuation=p.valuation,
        config=config,
        wildfire=wildfire,
        aoi_id=aoi,
        cells=cells,
        engines=production_engines() if cells else None,
    )
    header = {
        "mode": compare,
        "label_a": p.source_a.label,
        "label_b": p.source_b.label,
        "source_a": p.source_a.provenance(),
        "source_b": p.source_b.provenance(),
        "window": {
            "start": p.hours[0].isoformat(),
            "end": p.hours[-1].isoformat(),
            "valuation": p.hours[p.valuation].isoformat(),
        },
        "nodes": len(picked),
        "node_list": [list(n) for n in picked],
        "seed": s.seed,
        "aoi": aoi,
        "config_version": config.version,
        "config_sha256": config_sha,
    }
    doc = we.report_json(header=header, metrics=metrics, downstream=changes, verdict=verdict)
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"weather_equivalence_{compare}_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", we.report_markdown(doc))
    log.info(
        "weather_equivalence.done",
        outcome=verdict.outcome,
        report=str(report),
        nodes=len(picked),
        reasons=list(verdict.reasons),
    )
    return {"GO": 0, "NO-GO": 1, "INCONCLUSIVE": 3}[verdict.outcome]
