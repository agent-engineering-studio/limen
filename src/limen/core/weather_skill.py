"""La skill della pioggia prevista, per modello e anticipo (#827).

Una **coppia** è la pioggia di 24 ore prevista da un modello a un anticipo,
su un nodo del reticolo a 0,25°, accanto alla pioggia caduta nella stessa
finestra secondo una verità (``merging`` o ``era5``). Da qui:

- bias, MAE e RMSE;
- per ogni soglia di ``config/weather_skill.yaml``: POD, FAR (false alarm
  *ratio*), CSI e bias di frequenza;
- il Fractions Skill Score su vicinati di n x n nodi;
- lo spread-skill: lo scarto fra i modelli contro l'errore della loro media;
- la differenza di MAE appaiata contro il modello di riferimento, con
  l'intervallo bootstrap per giorno.

Tutto qui è puro: niente rete, niente disco. Una coppia esiste solo se le due
piogge sono misurate: una verità mancante esclude la finestra, non la conta
asciutta. Le metriche non mescolano mai due verità.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from importlib import resources
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from limen.core.benchmark import Intervallo

Node = tuple[float, float]
Reference = Literal["merging", "era5"]
ForecastSource = Literal["archive", "previous_runs"]

#: Gli anticipi che l'API delle corse passate sa dare (``pioggia_emessa``).
SUPPORTED_LEADS: frozenset[int] = frozenset({24, 48, 72})
#: La finestra verificata: la pioggia di un giorno.
WINDOW_HOURS = 24
GRID_STEP_DEG = 0.25


# ---------------------------------------------------------------------------
# Configurazione
# ---------------------------------------------------------------------------
class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FssConfig(_Strict):
    enabled: bool = True
    thresholds: tuple[str, ...] = ()
    windows_nodes: tuple[int, ...] = (1, 3, 5)

    @model_validator(mode="after")
    def _odd(self) -> FssConfig:
        if any(n < 1 or n % 2 == 0 for n in self.windows_nodes):
            raise ValueError("fss.windows_nodes: solo dispari ≥ 1 (il vicinato ha un centro)")
        return self


class ReferenceConfig(_Strict):
    era5_fallback: bool = True
    max_step_mm: float = Field(default=150.0, gt=0.0)
    box_half_deg: float = Field(default=0.125, gt=0.0)
    min_valid_share: float = Field(default=0.5, gt=0.0, le=1.0)


class SpreadConfig(_Strict):
    min_members: int = Field(default=3, ge=2)
    bins: int = Field(default=5, ge=1)


class BootstrapConfig(_Strict):
    replicates: int = Field(default=1000, ge=1)
    level: float = Field(default=0.90, gt=0.0, lt=1.0)
    seed: int = 827


class SamplingConfig(_Strict):
    seed: int = 827
    api_nodes: int = Field(default=60, ge=0)
    era5_nodes: int = Field(default=300, ge=0)
    batch_size: int = Field(default=100, ge=1, le=100)


class SkillConfig(_Strict):
    version: str
    leads_hours: tuple[int, ...] = (24, 48, 72)
    valid_hours_utc: tuple[int, ...] = (0,)
    models: tuple[str, ...]
    baseline_model: str
    min_pairs: int = Field(default=30, ge=1)
    thresholds_mm: dict[str, float]
    fss: FssConfig = FssConfig()
    reference: ReferenceConfig = ReferenceConfig()
    spread: SpreadConfig = SpreadConfig()
    bootstrap: BootstrapConfig = BootstrapConfig()
    sampling: SamplingConfig = SamplingConfig()
    regions: dict[str, tuple[float, float, float, float]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _coherent(self) -> SkillConfig:
        if not self.leads_hours or not set(self.leads_hours) <= SUPPORTED_LEADS:
            raise ValueError(f"leads_hours: solo fra {sorted(SUPPORTED_LEADS)}")
        if any(h % 6 or not 0 <= h < 24 for h in self.valid_hours_utc):
            raise ValueError("valid_hours_utc: ore di corsa, multipli di 6 in [0, 24)")
        if self.baseline_model not in self.models:
            raise ValueError("baseline_model deve essere fra i models")
        if not self.thresholds_mm or any(v <= 0 for v in self.thresholds_mm.values()):
            raise ValueError("thresholds_mm: almeno una soglia, tutte > 0")
        unknown = set(self.fss.thresholds) - set(self.thresholds_mm)
        if unknown:
            raise ValueError(f"fss.thresholds sconosciute: {sorted(unknown)}")
        return self


def config_text(path: Path | None = None) -> str:
    if path is not None:
        return path.read_text("utf-8")
    return resources.files("limen.config").joinpath("weather_skill.yaml").read_text("utf-8")


def load_config(path: Path | None = None) -> SkillConfig:
    """Il protocollo dello YAML del pacchetto, o di ``path`` se dato."""
    return SkillConfig.model_validate(yaml.safe_load(config_text(path)))


# ---------------------------------------------------------------------------
# Coppie
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Pair:
    model: str
    lead_hours: int
    node: Node
    valid_end: datetime
    forecast_mm: float
    observed_mm: float
    reference: Reference
    source: ForecastSource
    region: str
    season: str


def season(t: datetime) -> str:
    """La stagione meteorologica (DJF inverno, …) della fine della finestra."""
    return ("inverno", "primavera", "estate", "autunno")[(t.month % 12) // 3]


def region_of(node: Node, regions: Mapping[str, tuple[float, float, float, float]]) -> str:
    lon, lat = node
    for name, (w, s, e, n) in regions.items():
        if w <= lon <= e and s <= lat <= n:
            return name
    return "altro"


def window_sum(values: Mapping[datetime, float | None], hours: Sequence[datetime]) -> float | None:
    """La somma delle ore ``hours``; ``None`` se anche una manca."""
    total = 0.0
    for h in hours:
        v = values.get(h)
        if v is None or not math.isfinite(v):
            return None
        total += max(v, 0.0)
    return total


# ---------------------------------------------------------------------------
# Metriche continue e categoriche
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class Continuous:
    n: int
    bias: float | None
    mae: float | None
    rmse: float | None
    mean_forecast: float | None
    mean_observed: float | None


def continuous(pairs: Sequence[Pair]) -> Continuous:
    if not pairs:
        return Continuous(0, None, None, None, None, None)
    err = [p.forecast_mm - p.observed_mm for p in pairs]
    return Continuous(
        n=len(pairs),
        bias=fmean(err),
        mae=fmean(abs(e) for e in err),
        rmse=math.sqrt(fmean(e * e for e in err)),
        mean_forecast=fmean(p.forecast_mm for p in pairs),
        mean_observed=fmean(p.observed_mm for p in pairs),
    )


@dataclass(frozen=True, slots=True)
class Contingency:
    hits: int
    misses: int
    false_alarms: int
    correct_negatives: int

    @property
    def pod(self) -> float | None:
        d = self.hits + self.misses
        return self.hits / d if d else None

    @property
    def far(self) -> float | None:
        """False alarm *ratio*: delle previsioni sopra soglia, quante a vuoto."""
        d = self.hits + self.false_alarms
        return self.false_alarms / d if d else None

    @property
    def csi(self) -> float | None:
        d = self.hits + self.misses + self.false_alarms
        return self.hits / d if d else None

    @property
    def frequency_bias(self) -> float | None:
        d = self.hits + self.misses
        return (self.hits + self.false_alarms) / d if d else None


def contingency(pairs: Iterable[Pair], threshold_mm: float) -> Contingency:
    h = m = f = c = 0
    for p in pairs:
        fc, ob = p.forecast_mm >= threshold_mm, p.observed_mm >= threshold_mm
        if fc and ob:
            h += 1
        elif ob:
            m += 1
        elif fc:
            f += 1
        else:
            c += 1
    return Contingency(h, m, f, c)


# ---------------------------------------------------------------------------
# Fractions Skill Score
# ---------------------------------------------------------------------------
def _index(node: Node, step: float = GRID_STEP_DEG) -> tuple[int, int]:
    return (round(node[0] / step), round(node[1] / step))


def fss(pairs: Iterable[Pair], threshold_mm: float, window_nodes: int) -> float | None:
    """Il FSS aggregato sui campi (modello, anticipo, finestra, verità) delle coppie.

    Le frazioni di un nodo si contano sui soli vicini con entrambe le piogge:
    un vicino non misurato non è un vicino asciutto. ``None`` se il
    denominatore è zero (nessun evento né previsto né osservato).
    """
    fields: dict[tuple[str, int, datetime, str], dict[tuple[int, int], Pair]] = defaultdict(dict)
    for p in pairs:
        fields[(p.model, p.lead_hours, p.valid_end, p.reference)][_index(p.node)] = p
    half = window_nodes // 2
    num = den = 0.0
    for field in fields.values():
        for i, j in field:
            near = [
                field[(i + di, j + dj)]
                for di in range(-half, half + 1)
                for dj in range(-half, half + 1)
                if (i + di, j + dj) in field
            ]
            pf = sum(q.forecast_mm >= threshold_mm for q in near) / len(near)
            po = sum(q.observed_mm >= threshold_mm for q in near) / len(near)
            num += (pf - po) ** 2
            den += pf * pf + po * po
    return 1.0 - num / den if den else None


# ---------------------------------------------------------------------------
# Spread-skill
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class SpreadBin:
    n: int
    mean_spread: float
    mean_abs_error: float
    rmse: float


@dataclass(frozen=True, slots=True)
class SpreadSkill:
    members: int
    n: int
    correlation: float | None
    bins: tuple[SpreadBin, ...]


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = fmean(xs), fmean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def spread_skill(pairs: Iterable[Pair], *, min_members: int, bins: int) -> SpreadSkill:
    """Lo scarto fra i modelli (deviazione standard) contro |media - osservata|.

    Un insieme è (anticipo, nodo, finestra, verità) con almeno ``min_members``
    modelli. Le classi di scarto sono quantili, le più strette prima: in un
    insieme ben tarato l'errore cresce con lo scarto.
    """
    groups: dict[tuple[int, Node, datetime, str], list[Pair]] = defaultdict(list)
    for p in pairs:
        groups[(p.lead_hours, p.node, p.valid_end, p.reference)].append(p)
    rows: list[tuple[float, float]] = []
    for members in groups.values():
        if len({p.model for p in members}) < min_members:
            continue
        values = [p.forecast_mm for p in members]
        rows.append((pstdev(values), abs(fmean(values) - members[0].observed_mm)))
    rows.sort()
    out: list[SpreadBin] = []
    if rows:
        k = min(bins, len(rows))
        for b in range(k):
            chunk = rows[b * len(rows) // k : (b + 1) * len(rows) // k]
            out.append(
                SpreadBin(
                    n=len(chunk),
                    mean_spread=fmean(s for s, _ in chunk),
                    mean_abs_error=fmean(e for _, e in chunk),
                    rmse=math.sqrt(fmean(e * e for _, e in chunk)),
                )
            )
    return SpreadSkill(
        members=min_members,
        n=len(rows),
        correlation=_pearson([s for s, _ in rows], [e for _, e in rows]),
        bins=tuple(out),
    )


# ---------------------------------------------------------------------------
# Confronto appaiato
# ---------------------------------------------------------------------------
def _quantiles(values: list[float], level: float) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    values = sorted(values)
    a = (1.0 - level) / 2.0

    def q(p: float) -> float:
        return values[min(len(values) - 1, max(0, math.floor(p * len(values))))]

    return q(a), q(1.0 - a)


def paired_mae_difference(
    pairs: Iterable[Pair], model: str, baseline: str, cfg: BootstrapConfig
) -> tuple[int, Intervallo]:
    """MAE(``model``) - MAE(``baseline``) sulle stesse (nodo, finestra), con
    l'intervallo bootstrap che ricampiona i giorni. Negativo = ``model`` sbaglia meno."""
    by_key: dict[tuple[Node, datetime], dict[str, Pair]] = defaultdict(dict)
    for p in pairs:
        if p.model in (model, baseline):
            by_key[(p.node, p.valid_end)][p.model] = p
    per_day: dict[date, list[float]] = defaultdict(list)
    for (_, end), both in by_key.items():
        if model in both and baseline in both:
            a, b = both[model], both[baseline]
            per_day[end.date()].append(
                abs(a.forecast_mm - a.observed_mm) - abs(b.forecast_mm - b.observed_mm)
            )
    days = sorted(per_day)
    n = sum(len(v) for v in per_day.values())
    if not days:
        return 0, Intervallo(None, None, None)

    def mean_of(chosen: Iterable[date]) -> float:
        rows = [x for d in chosen for x in per_day[d]]
        return fmean(rows)

    rng = random.Random(cfg.seed)
    samples = [mean_of(rng.choice(days) for _ in days) for _ in range(cfg.replicates)]
    low, high = _quantiles(samples, cfg.level)
    return n, Intervallo(mean_of(days), low, high)


# ---------------------------------------------------------------------------
# Il documento
# ---------------------------------------------------------------------------
def _clean(value: Any) -> Any:
    if isinstance(value, float):
        return None if not math.isfinite(value) else round(value, 4)
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    return value


def _cell(pairs: Sequence[Pair], cfg: SkillConfig) -> dict[str, Any]:
    c = continuous(pairs)
    cats = {}
    for name, mm in cfg.thresholds_mm.items():
        t = contingency(pairs, mm)
        cats[name] = {
            "threshold_mm": mm,
            "hits": t.hits,
            "misses": t.misses,
            "false_alarms": t.false_alarms,
            "correct_negatives": t.correct_negatives,
            "pod": t.pod,
            "far": t.far,
            "csi": t.csi,
            "frequency_bias": t.frequency_bias,
        }
    return {
        "n": c.n,
        "readable": c.n >= cfg.min_pairs,
        "bias_mm": c.bias,
        "mae_mm": c.mae,
        "rmse_mm": c.rmse,
        "mean_forecast_mm": c.mean_forecast,
        "mean_observed_mm": c.mean_observed,
        "categorical": cats,
    }


def summarize(
    pairs: Sequence[Pair], cfg: SkillConfig, *, header: Mapping[str, Any]
) -> dict[str, Any]:
    """Il documento JSON della misura: per verità, modello e anticipo, poi per
    regione e stagione, FSS, spread-skill e confronto appaiato."""
    by: dict[tuple[str, str, int], list[Pair]] = defaultdict(list)
    for p in pairs:
        by[(p.reference, p.model, p.lead_hours)].append(p)
    skill: list[dict[str, Any]] = []
    for (ref, model, lead), group in sorted(by.items()):
        row: dict[str, Any] = {
            "reference": ref,
            "model": model,
            "lead_hours": lead,
            "sources": dict(sorted(_count(p.source for p in group).items())),
            **_cell(group, cfg),
        }
        row["by_region"] = {
            k: _cell(v, cfg) for k, v in sorted(_split(group, lambda p: p.region).items())
        }
        row["by_season"] = {
            k: _cell(v, cfg) for k, v in sorted(_split(group, lambda p: p.season).items())
        }
        if cfg.fss.enabled:
            archived = [p for p in group if p.source == "archive"]
            row["fss"] = {
                name: {
                    str(n): fss(archived, cfg.thresholds_mm[name], n) for n in cfg.fss.windows_nodes
                }
                for name in cfg.fss.thresholds
            }
        if model != cfg.baseline_model:
            n, diff = paired_mae_difference(
                [*by.get((ref, cfg.baseline_model, lead), []), *group],
                model,
                cfg.baseline_model,
                cfg.bootstrap,
            )
            row["vs_baseline"] = {
                "baseline": cfg.baseline_model,
                "pairs": n,
                "mae_difference_mm": {"estimate": diff.stima, "low": diff.basso, "high": diff.alto},
            }
        skill.append(row)

    spread: list[dict[str, Any]] = []
    leads_refs = sorted({(p.reference, p.lead_hours) for p in pairs})
    for ref, lead in leads_refs:
        s = spread_skill(
            [p for p in pairs if p.reference == ref and p.lead_hours == lead],
            min_members=cfg.spread.min_members,
            bins=cfg.spread.bins,
        )
        spread.append(
            {
                "reference": ref,
                "lead_hours": lead,
                "ensembles": s.n,
                "min_members": s.members,
                "correlation": s.correlation,
                "bins": [
                    {
                        "n": b.n,
                        "mean_spread_mm": b.mean_spread,
                        "mean_abs_error_mm": b.mean_abs_error,
                        "rmse_mm": b.rmse,
                    }
                    for b in s.bins
                ],
            }
        )
    doc: dict[str, Any] = _clean(
        {
            **header,
            "config_version": cfg.version,
            "pairs": len(pairs),
            "skill": skill,
            "spread_skill": spread,
        }
    )
    return doc


def _count(items: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for i in items:
        out[i] += 1
    return dict(out)


def _split(pairs: Iterable[Pair], key: Any) -> dict[str, list[Pair]]:
    out: dict[str, list[Pair]] = defaultdict(list)
    for p in pairs:
        out[key(p)].append(p)
    return out


def _fmt(value: Any, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def report_markdown(doc: Mapping[str, Any]) -> str:
    """Il report leggibile, per ``limen archivia-report``."""
    out = [
        "# Skill della pioggia prevista per modello e anticipo (#827)",
        "",
        f"- Finestre: dal {doc.get('start')} al {doc.get('end')}, pioggia di 24 ore "
        f"che finisce alle {doc.get('valid_hours_utc')} UTC",
        f"- Coppie: {doc.get('pairs')} · protocollo `{doc.get('config_version')}`",
        f"- Verità: {doc.get('reference_mode')}; ERA5 è una rianalisi, non un'osservazione: "
        "le sue righe non si leggono come quelle del «Merging».",
        "- Una verità mancante (fotogramma assente, rifiutato dal controllo di salto o "
        "oltre il record) esclude la finestra: non vale zero.",
        "",
    ]
    q = doc.get("reference_quality") or {}
    if q:
        out += [
            "## Qualità dei fotogrammi «Merging»",
            "",
            "| blocchi | mancanti | rifiutati | pixel mascherati | pixel oltre il record |",
            "|---:|---:|---:|---:|---:|",
            f"| {q.get('blocks')} | {q.get('missing')} | {q.get('rejected')} | "
            f"{q.get('pixels_masked')} | {q.get('beyond_record')} |",
            "",
        ]
    thresholds = list((doc.get("thresholds_mm") or {}).keys())
    out += [
        "## Skill per verità, modello e anticipo",
        "",
        "| verità | modello | anticipo | n | bias | MAE | RMSE | "
        + " | ".join(f"CSI ≥{t}" for t in thresholds)
        + " | ΔMAE vs riferimento [IC] |",
        "|---|---|---:|---:|---:|---:|---:|" + "---:|" * len(thresholds) + "---|",
    ]
    for r in doc.get("skill", []):
        cats = r.get("categorical", {})
        vs = r.get("vs_baseline")
        delta = "—"
        if vs:
            d = vs["mae_difference_mm"]
            delta = f"{_fmt(d['estimate'])} [{_fmt(d['low'])}, {_fmt(d['high'])}]"
        flag = "" if r.get("readable") else " (poche)"
        out.append(
            f"| {r['reference']} | {r['model']} | +{r['lead_hours']} h | {r['n']}{flag} | "
            f"{_fmt(r.get('bias_mm'))} | {_fmt(r.get('mae_mm'))} | {_fmt(r.get('rmse_mm'))} | "
            + " | ".join(_fmt(cats.get(t, {}).get("csi")) for t in thresholds)
            + f" | {delta} |"
        )
    out += ["", "## Categorie per soglia (POD / FAR / CSI / bias di frequenza)", ""]
    for r in doc.get("skill", []):
        out.append(f"**{r['reference']} · {r['model']} · +{r['lead_hours']} h**")
        out.append("")
        out.append("| soglia | POD | FAR | CSI | FBI | eventi osservati |")
        out.append("|---|---:|---:|---:|---:|---:|")
        for name, c in r.get("categorical", {}).items():
            out.append(
                f"| {name} (≥{c['threshold_mm']} mm) | {_fmt(c['pod'])} | {_fmt(c['far'])} | "
                f"{_fmt(c['csi'])} | {_fmt(c['frequency_bias'])} | {c['hits'] + c['misses']} |"
            )
        out.append("")
    out += ["## Per regione e stagione (MAE, mm)", ""]
    for r in doc.get("skill", []):
        parts = [f"{k} {_fmt(v.get('mae_mm'))} (n={v['n']})" for k, v in r["by_region"].items()]
        seasons = [f"{k} {_fmt(v.get('mae_mm'))} (n={v['n']})" for k, v in r["by_season"].items()]
        out.append(
            f"- {r['reference']} · {r['model']} · +{r['lead_hours']} h — regioni: "
            f"{'; '.join(parts) or '—'} — stagioni: {'; '.join(seasons) or '—'}"
        )
    fss_rows = [r for r in doc.get("skill", []) if r.get("fss")]
    if fss_rows:
        out += ["", "## Fractions Skill Score (solo archivio delle corse)", ""]
        for r in fss_rows:
            bits = [
                f"{t}: " + ", ".join(f"{n}x{n} {_fmt(v)}" for n, v in w.items())
                for t, w in r["fss"].items()
            ]
            out.append(
                f"- {r['reference']} · {r['model']} · +{r['lead_hours']} h — {'; '.join(bits)}"
            )
    out += ["", "## Spread-skill (scarto fra modelli contro errore della media)", ""]
    for s in doc.get("spread_skill", []):
        out.append(
            f"- {s['reference']} · +{s['lead_hours']} h — insiemi {s['ensembles']} "
            f"(≥{s['min_members']} modelli), correlazione {_fmt(s.get('correlation'))}"
        )
        for b in s.get("bins", []):
            out.append(
                f"  - scarto medio {_fmt(b['mean_spread_mm'])} mm → errore medio "
                f"{_fmt(b['mean_abs_error_mm'])} mm (n={b['n']})"
            )
    out += [
        "",
        "Misura soltanto: nessun punteggio, soglia o allerta cambia. Il GO/NO-GO di un "
        "modello o di una miscela resta una decisione umana (#827).",
    ]
    return "\n".join(out) + "\n"
