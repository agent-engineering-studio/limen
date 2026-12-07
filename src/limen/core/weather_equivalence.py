"""Equivalenza di due fonti meteo: metriche, effetto a valle, verdetto (#860).

Il cancello scientifico prima della migrazione meteo (#850): due fonti (API
pubblica e istanza propria, istanza e archivio delle corse, istanza e ERA5
del CDS) lette sugli **stessi nodi e sulle stesse ore**, confrontate su ciò
che i motori leggono davvero:

- la pioggia oraria e le sue cumulate a 24 e 72 ore, e API_30;
- gli ingressi FWI all'ora del mezzogiorno di ``wildfire.yaml``
  (temperatura, umidità, vento, pioggia delle 24 ore prima);
- l'effetto a valle: la quota di celle la cui classe di frana, alluvione o
  incendio cambierebbe, con i motori puri, a parità di tutto il resto.

Tutto qui è puro: niente rete, niente database, niente scritture. Le
tolleranze stanno in ``config/weather_equivalence.yaml``.

Mancante non è zero: un'ora ``None`` resta mancante, e una cumulata con anche
una sola ora mancante non si calcola. Le ore mancanti si contano per fonte, e
una coppia entra nelle metriche solo se le due fonti hanno il valore.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    DynamicInputs,
    FireWeatherState,
    RainfallSample,
    RainfallSeries,
    StaticFactors,
)
from limen.core.scoring.base import ScoringEngine
from limen.integrations.openmeteo.dtos import WeatherSample

Outcome = Literal["GO", "NO-GO", "INCONCLUSIVE"]
Node = tuple[float, float]

RAIN_VARIABLES: tuple[str, ...] = ("rain_1h", "rain_24h", "rain_72h", "api_30")
FWI_VARIABLES: tuple[str, ...] = (
    "fwi_temperature_c",
    "fwi_relative_humidity_pct",
    "fwi_wind_speed_kmh",
    "fwi_rain_24h_mm",
)
VARIABLES: tuple[str, ...] = RAIN_VARIABLES + FWI_VARIABLES

#: Quali variabili legge ogni consumatore: la pioggia per frana e alluvione,
#: il mezzogiorno per la catena FWI.
CONSUMERS: dict[HazardType, tuple[str, ...]] = {
    HazardType.LANDSLIDE: ("rain_1h", "rain_24h", "rain_72h", "api_30"),
    HazardType.FLOOD: ("rain_1h", "rain_72h"),
    HazardType.WILDFIRE: FWI_VARIABLES,
}

#: Le variabili che sono una somma di pioggia: per loro il bias relativo ha senso.
_SUMS = frozenset({"rain_1h", "rain_24h", "rain_72h", "api_30", "fwi_rain_24h_mm"})

_GRID_STEP_DEG = 0.25


# ---------------------------------------------------------------------------
# Configurazione
# ---------------------------------------------------------------------------
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class VariableTolerance(_Strict):
    max_abs_bias: float | None = Field(default=None, ge=0.0)
    max_rel_bias: float | None = Field(default=None, ge=0.0)
    max_mae: float | None = Field(default=None, ge=0.0)
    max_abs_diff: float | None = Field(default=None, ge=0.0)
    min_wet_dry_agreement: float | None = Field(default=None, ge=0.0, le=1.0)
    max_missing_share: float | None = Field(default=None, ge=0.0, le=1.0)


class DownstreamTolerance(_Strict):
    max_class_change_share: dict[HazardType, float] = Field(default_factory=dict)


class Sampling(_Strict):
    nodes: int = Field(default=20, ge=1)
    seed: int = 860
    batch_size: int = Field(default=100, ge=1, le=100)
    max_cells_per_node: int = Field(default=200, ge=1)
    max_public_nodes: int = Field(default=500, ge=1)


class Windows(_Strict):
    lookback_days: int = Field(default=3, ge=1)
    horizon_hours: int = Field(default=72, ge=0)
    archive_days: int = Field(default=35, ge=1)
    archive_lag_days: int = Field(default=7, ge=0)
    flood_window_hours: int = Field(default=72, ge=1)
    api_days: int = Field(default=30, ge=1)


class EquivalenceConfig(_Strict):
    version: str
    min_pairs: int = Field(default=24, ge=1)
    required: tuple[str, ...] = ()
    wet_threshold_mm: dict[str, float] = Field(default_factory=dict)
    variables: dict[str, VariableTolerance] = Field(default_factory=dict)
    downstream: DownstreamTolerance = DownstreamTolerance()
    sampling: Sampling = Sampling()
    windows: Windows = Windows()


def config_text(path: Path | None = None) -> str:
    if path is not None:
        return path.read_text("utf-8")
    return resources.files("limen.config").joinpath("weather_equivalence.yaml").read_text("utf-8")


def load_config(path: Path | None = None) -> EquivalenceConfig:
    """Le tolleranze dello YAML del pacchetto, o di ``path`` se dato."""
    cfg = EquivalenceConfig.model_validate(yaml.safe_load(config_text(path)))
    unknown = (set(cfg.variables) | set(cfg.required) | set(cfg.wet_threshold_mm)) - set(VARIABLES)
    if unknown:
        raise ValueError(f"variabili sconosciute in weather_equivalence: {sorted(unknown)}")
    return cfg


# ---------------------------------------------------------------------------
# Serie allineate
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Aligned:
    """Le serie di un nodo sulle ore attese; ``None`` = ora non misurata."""

    precipitation: tuple[float | None, ...]
    temperature: tuple[float | None, ...]
    humidity: tuple[float | None, ...]
    wind: tuple[float | None, ...]

    @property
    def has_fire_weather(self) -> bool:
        """La fonte porta il meteo d'incendio (l'archivio delle corse e il CDS no)."""
        return any(v is not None for v in self.temperature)


def align(samples: Iterable[WeatherSample], hours: Sequence[datetime]) -> Aligned:
    """Le serie di ``samples`` sulle ore ``hours``; un'ora assente resta ``None``."""
    by_hour = {s.timestamp: s for s in samples}
    picked = [by_hour.get(h) for h in hours]
    return Aligned(
        precipitation=tuple(None if s is None else s.precipitation_mm for s in picked),
        temperature=tuple(None if s is None else s.temperature_c for s in picked),
        humidity=tuple(None if s is None else s.relative_humidity_pct for s in picked),
        wind=tuple(None if s is None else s.wind_speed_kmh for s in picked),
    )


def rolling_sum(values: Sequence[float | None], window: int) -> list[float | None]:
    """La somma delle ``window`` ore che finiscono a ogni ora.

    ``None`` prima che la finestra sia piena e dove anche un'ora manca: una
    cumulata con un buco sarebbe un minimo, non la pioggia.
    """
    out: list[float | None] = []
    for i in range(len(values)):
        if i < window - 1:
            out.append(None)
            continue
        chunk = values[i - window + 1 : i + 1]
        out.append(None if any(v is None for v in chunk) else float(sum(v or 0.0 for v in chunk)))
    return out


def _expected_from(window: int) -> int:
    return window - 1


def variable_series(
    aligned: Aligned,
    hours: Sequence[datetime],
    variable: str,
    *,
    noon_hour: int,
    api_hours: int,
) -> tuple[list[float | None], int]:
    """I valori di ``variable`` e quanti posti attesi precedono il primo valido.

    Il secondo numero dice da quale posizione la variabile è definita (una
    cumulata a 72 ore non esiste nelle prime 71): quei posti non sono ore
    mancanti, e non si contano.
    """
    rain = aligned.precipitation
    if variable == "rain_1h":
        return list(rain), 0
    if variable == "rain_24h":
        return rolling_sum(rain, 24), _expected_from(24)
    if variable == "rain_72h":
        return rolling_sum(rain, 72), _expected_from(72)
    if variable == "api_30":
        return rolling_sum(rain, api_hours), _expected_from(api_hours)
    noon = [i for i, h in enumerate(hours) if h.hour == noon_hour]
    if variable == "fwi_rain_24h_mm":
        acc = rolling_sum(rain, 24)
        valid = [i for i in noon if i >= 23]
        return [acc[i] for i in valid], 0
    column = {
        "fwi_temperature_c": aligned.temperature,
        "fwi_relative_humidity_pct": aligned.humidity,
        "fwi_wind_speed_kmh": aligned.wind,
    }[variable]
    return [column[i] for i in noon], 0


# ---------------------------------------------------------------------------
# Metriche
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class VariableMetrics:
    variable: str
    #: ``False`` quando una delle due fonti non porta la variabile (il meteo
    #: d'incendio dall'archivio delle corse o dal CDS): non misurata, non uguale.
    applicable: bool
    expected: int = 0
    pairs: int = 0
    missing_a: int = 0
    missing_b: int = 0
    #: media(B - A)
    bias: float | None = None
    #: (somma(B) - somma(A)) / somma(A), solo per le piogge e con somma(A) > 0.
    rel_bias: float | None = None
    mae: float | None = None
    max_abs_diff: float | None = None
    wet_dry_agreement: float | None = None

    @property
    def missing_share(self) -> float | None:
        if self.expected == 0:
            return None
        return max(self.missing_a, self.missing_b) / self.expected


def pair_metrics(
    variable: str,
    a: Sequence[float | None],
    b: Sequence[float | None],
    *,
    wet_threshold: float | None = None,
) -> VariableMetrics:
    """Bias, MAE, differenza massima e accordo bagnato/asciutto sulle coppie complete."""
    if len(a) != len(b):
        raise ValueError(f"{variable}: serie di lunghezza diversa ({len(a)} e {len(b)})")
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    base = VariableMetrics(
        variable=variable,
        applicable=True,
        expected=len(a),
        pairs=len(pairs),
        missing_a=sum(v is None for v in a),
        missing_b=sum(v is None for v in b),
    )
    if not pairs:
        return base
    diffs = [y - x for x, y in pairs]
    sum_a = sum(x for x, _ in pairs)
    rel = (sum(y for _, y in pairs) - sum_a) / sum_a if variable in _SUMS and sum_a > 0 else None
    wet = (
        sum((x >= wet_threshold) == (y >= wet_threshold) for x, y in pairs) / len(pairs)
        if wet_threshold is not None
        else None
    )
    return VariableMetrics(
        variable=variable,
        applicable=True,
        expected=base.expected,
        pairs=base.pairs,
        missing_a=base.missing_a,
        missing_b=base.missing_b,
        bias=sum(diffs) / len(diffs),
        rel_bias=rel,
        mae=sum(abs(d) for d in diffs) / len(diffs),
        max_abs_diff=max(abs(d) for d in diffs),
        wet_dry_agreement=wet,
    )


def compare(
    nodes_a: Sequence[Aligned],
    nodes_b: Sequence[Aligned],
    hours: Sequence[datetime],
    config: EquivalenceConfig,
    *,
    noon_hour: int,
) -> dict[str, VariableMetrics]:
    """Le metriche di ogni variabile, con le coppie di tutti i nodi insieme."""
    if len(nodes_a) != len(nodes_b):
        raise ValueError("le due fonti devono avere gli stessi nodi")
    fire = any(n.has_fire_weather for n in nodes_a) and any(n.has_fire_weather for n in nodes_b)
    api_hours = config.windows.api_days * 24
    out: dict[str, VariableMetrics] = {}
    for variable in VARIABLES:
        if variable in FWI_VARIABLES and not fire:
            out[variable] = VariableMetrics(variable=variable, applicable=False)
            continue
        all_a: list[float | None] = []
        all_b: list[float | None] = []
        for na, nb in zip(nodes_a, nodes_b, strict=True):
            va, skip = variable_series(
                na, hours, variable, noon_hour=noon_hour, api_hours=api_hours
            )
            vb, _ = variable_series(nb, hours, variable, noon_hour=noon_hour, api_hours=api_hours)
            all_a.extend(va[skip:])
            all_b.extend(vb[skip:])
        out[variable] = pair_metrics(
            variable, all_a, all_b, wet_threshold=config.wet_threshold_mm.get(variable)
        )
    return out


# ---------------------------------------------------------------------------
# Effetto a valle
# ---------------------------------------------------------------------------
def valuation_index(n_hours: int, horizon_hours: int) -> int:
    """L'ora a cui si valuta: ``horizon_hours`` prima dell'ultima, se ci stanno."""
    if n_hours == 0:
        raise ValueError("nessuna ora nella finestra")
    return max(n_hours - 1 - horizon_hours, 0)


def _window_sum(values: Sequence[float | None]) -> float | None:
    if not values or any(v is None for v in values):
        return None
    return float(sum(v or 0.0 for v in values))


def build_dynamic(
    aligned: Aligned,
    hours: Sequence[datetime],
    *,
    valuation: int,
    windows: Windows,
    fire_weather: FireWeatherState | None = None,
) -> DynamicInputs:
    """Gli ingressi dinamici di una cella da una fonte, come li legge lo sweep.

    La pioggia fino all'ora di valutazione per le frane, API_30 alla stessa
    ora, la pioggia delle ``flood_window_hours`` dopo (o prima, se la finestra
    non va oltre) per l'alluvione, la catena FWI già camminata per l'incendio.
    Il resto resta ``None``, uguale per le due fonti.
    """
    rain = aligned.precipitation
    series = RainfallSeries(
        samples=tuple(
            RainfallSample(timestamp=hours[i], precipitation_mm=rain[i])
            for i in range(valuation + 1)
        )
    )
    api_hours = windows.api_days * 24
    api = (
        _window_sum(rain[valuation - api_hours + 1 : valuation + 1])
        if valuation + 1 >= (api_hours)
        else None
    )
    w = windows.flood_window_hours
    if valuation + w < len(rain):
        flood = _window_sum(rain[valuation + 1 : valuation + 1 + w])
    elif valuation + 1 >= w:
        flood = _window_sum(rain[valuation - w + 1 : valuation + 1])
    else:
        flood = None
    return DynamicInputs(
        valuation_time=hours[valuation],
        rainfall=series,
        api_30_mm=api,
        flood_forecast_rain_72h_mm=flood,
        fire_weather=fire_weather,
    )


@dataclass(frozen=True, slots=True)
class ClassChange:
    hazard: HazardType
    cells: int
    changed: int
    #: B più alta di A / più bassa.
    up: int = 0
    down: int = 0
    #: Celle misurate con una fonte e non con l'altra (#143).
    measured_mismatch: int = 0
    transitions: dict[str, int] = field(default_factory=dict)

    @property
    def share(self) -> float | None:
        return self.changed / self.cells if self.cells else None


_LEVEL_ORDER = ("None", "Low", "Moderate", "High", "VeryHigh")


def class_changes(
    hazard: HazardType,
    engine: ScoringEngine[Any],
    pairs: Sequence[tuple[CellFeatureBundle, CellFeatureBundle]],
) -> ClassChange:
    """Quante celle cambiano classe passando dalla fonte A alla B. Pura.

    Il motore è quello della produzione, chiamato due volte sullo stesso
    terreno: la sola differenza fra le due chiamate è la fonte meteo.
    """
    if not pairs:
        return ClassChange(hazard=hazard, cells=0, changed=0)
    scores_a = engine.score_many([a for a, _ in pairs])
    scores_b = engine.score_many([b for _, b in pairs])
    transitions: Counter[str] = Counter()
    up = down = mismatch = 0
    for sa, sb in zip(scores_a, scores_b, strict=True):
        if sa.breakdown.measured() != sb.breakdown.measured():
            mismatch += 1
        la, lb = str(sa.level.value), str(sb.level.value)
        if la == lb:
            continue
        transitions[f"{la}->{lb}"] += 1
        if _LEVEL_ORDER.index(lb) > _LEVEL_ORDER.index(la):
            up += 1
        else:
            down += 1
    return ClassChange(
        hazard=hazard,
        cells=len(pairs),
        changed=up + down,
        up=up,
        down=down,
        measured_mismatch=mismatch,
        transitions=dict(sorted(transitions.items())),
    )


# ---------------------------------------------------------------------------
# Nodi e celle
# ---------------------------------------------------------------------------
def snap(lon: float, lat: float, step: float = _GRID_STEP_DEG) -> Node:
    """Il nodo del reticolo a 0,25° (IFS, ERA5, archivio delle corse) più vicino."""
    return (round(round(lon / step) * step, 4), round(round(lat / step) * step, 4))


def sample_nodes(candidates: Iterable[Node], n: int, seed: int) -> list[Node]:
    """``n`` nodi scelti col seme, sempre gli stessi per gli stessi candidati."""
    pool = sorted(set(candidates))
    if len(pool) <= n:
        return pool
    return sorted(random.Random(seed).sample(pool, n))


def cells_by_node(
    cells: Iterable[tuple[StaticFactors, float, float]],
    nodes: Sequence[Node],
    *,
    max_per_node: int,
    seed: int,
) -> dict[Node, list[StaticFactors]]:
    """Le celle di ogni nodo campionato (quelle il cui nodo più vicino è lui)."""
    wanted = set(nodes)
    grouped: dict[Node, list[StaticFactors]] = {n: [] for n in nodes}
    for sf, lon, lat in cells:
        node = snap(lon, lat)
        if node in wanted:
            grouped[node].append(sf)
    rng = random.Random(seed)
    out: dict[Node, list[StaticFactors]] = {}
    for node, group in grouped.items():
        group.sort(key=lambda s: s.cell_id)
        out[node] = rng.sample(group, max_per_node) if len(group) > max_per_node else group
    return out


# ---------------------------------------------------------------------------
# Verdetto
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Check:
    name: str
    value: float | None
    limit: float
    ok: bool


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Outcome
    checks: tuple[Check, ...]
    reasons: tuple[str, ...]


def _check_max(name: str, value: float | None, limit: float | None) -> Check | None:
    if limit is None or value is None:
        return None
    return Check(name, value, limit, abs(value) <= limit)


def evaluate(
    metrics: Mapping[str, VariableMetrics],
    downstream: Sequence[ClassChange],
    config: EquivalenceConfig,
) -> Verdict:
    """GO, NO-GO o INCONCLUSIVE contro le tolleranze dello YAML.

    NO-GO se una tolleranza è superata; INCONCLUSIVE se nessuna lo è ma una
    variabile richiesta non ha abbastanza coppie; GO altrimenti.
    """
    checks: list[Check] = []
    reasons: list[str] = []
    for name in config.required:
        m = metrics.get(name)
        if m is None or not m.applicable or m.pairs < config.min_pairs:
            reasons.append(f"{name}: coppie insufficienti ({0 if m is None else m.pairs})")
    for name, tol in config.variables.items():
        m = metrics.get(name)
        if m is None or not m.applicable or m.pairs < config.min_pairs:
            continue
        candidates = (
            _check_max(f"{name}.bias", m.bias, tol.max_abs_bias),
            _check_max(f"{name}.rel_bias", m.rel_bias, tol.max_rel_bias),
            _check_max(f"{name}.mae", m.mae, tol.max_mae),
            _check_max(f"{name}.max_abs_diff", m.max_abs_diff, tol.max_abs_diff),
            _check_max(f"{name}.missing_share", m.missing_share, tol.max_missing_share),
        )
        checks.extend(c for c in candidates if c is not None)
        if tol.min_wet_dry_agreement is not None and m.wet_dry_agreement is not None:
            checks.append(
                Check(
                    f"{name}.wet_dry_agreement",
                    m.wet_dry_agreement,
                    tol.min_wet_dry_agreement,
                    m.wet_dry_agreement >= tol.min_wet_dry_agreement,
                )
            )
    limits = config.downstream.max_class_change_share
    for change in downstream:
        limit = limits.get(change.hazard)
        if limit is not None and change.share is not None:
            checks.append(
                Check(
                    f"{change.hazard.value}.class_change_share",
                    change.share,
                    limit,
                    change.share <= limit,
                )
            )
    failed = [c for c in checks if not c.ok]
    if failed:
        outcome: Outcome = "NO-GO"
        reasons = [f"{c.name} = {c.value:.4g} oltre {c.limit:.4g}" for c in failed] + reasons
    elif reasons:
        outcome = "INCONCLUSIVE"
    else:
        outcome = "GO"
    return Verdict(outcome=outcome, checks=tuple(checks), reasons=tuple(reasons))


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def _clean(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_clean(v) for v in value]
    if isinstance(value, HazardType):
        return value.value
    return value


def consumers(
    metrics: Mapping[str, VariableMetrics], verdict: Verdict
) -> dict[str, dict[str, Any]]:
    """Per pericolo: le variabili che legge e quelle che non passano."""
    failed = {c.name.split(".")[0] for c in verdict.checks if not c.ok}
    out: dict[str, dict[str, Any]] = {}
    for hazard, names in CONSUMERS.items():
        applicable = [n for n in names if metrics.get(n) and metrics[n].applicable]
        out[hazard.value] = {
            "variables": list(names),
            "measured": applicable,
            "failing": sorted(n for n in names if n in failed),
            "class_change_failing": hazard.value in failed,
        }
    return out


def report_json(
    *,
    header: Mapping[str, Any],
    metrics: Mapping[str, VariableMetrics],
    downstream: Sequence[ClassChange],
    verdict: Verdict,
) -> dict[str, Any]:
    doc: dict[str, Any] = _clean(
        {
            **header,
            "variables": {
                k: {**asdict(m), "missing_share": m.missing_share} for k, m in metrics.items()
            },
            "consumers": consumers(metrics, verdict),
            "downstream": [{**asdict(c), "share": c.share} for c in downstream],
            "verdict": {
                "outcome": verdict.outcome,
                "reasons": list(verdict.reasons),
                "checks": [asdict(c) for c in verdict.checks],
            },
        }
    )
    return doc


def _fmt(value: float | None, digits: int = 3) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def report_markdown(doc: Mapping[str, Any]) -> str:
    """Il riassunto breve, adatto a ``limen archivia-report``."""
    v = doc["verdict"]
    lines = [
        f"# Equivalenza meteo: {doc['label_a']} contro {doc['label_b']}",
        "",
        f"**Esito: {v['outcome']}** (tolleranze `{doc['config_version']}`, "
        f"impronta `{doc['config_sha256'][:12]}`). Misura soltanto: niente è stato "
        "commutato né scritto; la decisione GO/NO-GO resta umana.",
        "",
        f"- Confronto: `{doc['mode']}`; finestra {doc['window']['start']} → "
        f"{doc['window']['end']} UTC, valutazione {doc['window']['valuation']}.",
        f"- Nodi: {doc['nodes']} (seme {doc['seed']}); AOI: {doc.get('aoi') or '—'}.",
        "- B - A: bias positivo vuol dire che la fonte B dà di più.",
        "",
        "| variabile | coppie | mancanti A | mancanti B | bias | bias rel. | MAE "
        "| max | bagnato/asciutto |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for name, m in doc["variables"].items():
        if not m["applicable"]:
            lines.append(f"| {name} | non applicabile | | | | | | | |")
            continue
        lines.append(
            f"| {name} | {m['pairs']} | {m['missing_a']} | {m['missing_b']} | "
            f"{_fmt(m['bias'])} | {_fmt(m['rel_bias'])} | {_fmt(m['mae'])} | "
            f"{_fmt(m['max_abs_diff'])} | {_fmt(m['wet_dry_agreement'])} |"
        )
    lines += ["", "## Effetto a valle", ""]
    if doc["downstream"]:
        lines += [
            "| pericolo | celle | cambiate | quota | su | giù | misurate da una sola |",
            "|---|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {c['hazard']} | {c['cells']} | {c['changed']} | {_fmt(c['share'], 4)} | "
            f"{c['up']} | {c['down']} | {c['measured_mismatch']} |"
            for c in doc["downstream"]
        ]
    else:
        lines.append("Non calcolato: serve `--aoi` per leggere il terreno delle celle.")
    if v["reasons"]:
        lines += ["", "## Motivi", "", *(f"- {r}" for r in v["reasons"])]
    return "\n".join(lines) + "\n"
