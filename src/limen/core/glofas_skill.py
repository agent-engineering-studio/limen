"""La skill delle previsioni GloFAS per anticipo (#808): la parte pura.

Il protocollo è quello di ``benchmarks/skill.py`` di glofas-ewds, che resta
nel repository della libreria e non nel pacchetto: sulle celle fluviali delle
piene note (``config/glofas_skill.yaml``), ogni ri-previsione di GloFAS 4 dà
per ogni giorno d'anticipo la quota di membri sopra la portata biennale
ufficiale della cella, confrontata con la rianalisi dello stesso giorno.
Punteggi (hit rate, FAR, Brier, affidabilità) da :mod:`glofas_ewds.skill`.

Il lavoro è diviso in **frammenti** di un mese: ``<anno>-<mese>.json``, lo
stesso formato dei frammenti del benchmark (per cella: le probabilità di ogni
corsa a 2, 5 e 20 anni e la rianalisi dei giorni del mese). Un frammento
fatto non si richiede più; i giorni d'anticipo che cadono nel mese dopo li dà
il frammento di quel mese, quando c'è: non saputo non è «nessuna piena».

Niente I/O qui, se non la lettura dei frammenti e dello YAML.
"""

from __future__ import annotations

import calendar
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import numpy as np
import numpy.typing as npt
import yaml
from glofas_ewds import Area, exceedance_by_lead
from glofas_ewds.cells import point_for_cell
from glofas_ewds.request import FORECAST_DAYS, REFORECAST_YEARS
from glofas_ewds.skill import by_lead
from glofas_ewds.trust import size_class
from pydantic import BaseModel, ConfigDict, Field, model_validator

SIZES = ("large", "medium", "small")
KINDS = ("long", "flash")
PERIODS = ("2", "5", "20")
_SHARD = re.compile(r"^(\d{4})-(\d{2})\.json$")


class _Rigido(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Flood(_Rigido):
    id: str
    kind: Literal["long", "flash"]
    start: date
    end: date
    river_cell: tuple[float, float]
    thresholds_m3s: dict[str, float]


class Canary(_Rigido):
    area: tuple[float, float, float, float]
    node: tuple[float, float]
    #: Il passaggio a GloFAS v5: una corsa prima di questo giorno non prova v5.
    cutover: date | None = None
    #: Per forma, i segni della versione nei file (attributo → testo contenuto):
    #: vuoto, la versione dei dati non si accerta (#978).
    version_markers: dict[str, dict[str, str]] = Field(default_factory=dict)
    #: Quanto vale una prova del reforecast v5 prima di rifarla (#1044).
    proof_max_age_days: int = Field(default=30, ge=1)


class SkillConfig(_Rigido):
    version: str
    warn_at: float = Field(gt=0, le=1)
    bins: int = Field(ge=1)
    years: tuple[int, int]
    months_per_run: int = Field(ge=1, le=12)
    canary: Canary
    floods: list[Flood]

    @model_validator(mode="after")
    def _anni(self) -> SkillConfig:
        check_years(*self.years)
        return self


def config_text() -> str:
    return resources.files("limen.config").joinpath("glofas_skill.yaml").read_text("utf-8")


@cache
def config() -> SkillConfig:
    return SkillConfig.model_validate(yaml.safe_load(config_text()))


def check_years(first: int, last: int) -> tuple[int, int]:
    lo, hi = REFORECAST_YEARS
    if not lo <= first <= last <= hi:
        raise ValueError(f"anni delle ri-previsioni GloFAS 4: {lo}-{hi}, non {first}-{last}")
    return first, last


def parse_years(text: str, default: tuple[int, int]) -> tuple[int, int]:
    """``2003-2023`` o ``2014``; vuoto ⇒ ``default``."""
    text = text.strip()
    if not text:
        return default
    first, _, last = text.partition("-")
    return check_years(int(first), int(last or first))


# --- le celle -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Cell:
    key: str
    cell: tuple[float, float]
    node: tuple[float, float]
    thresholds: Mapping[str, float]
    size: str


def cell_key(cell: Sequence[float]) -> str:
    return f"{cell[0]:.3f},{cell[1]:.3f}"


def cells(floods: Iterable[Flood]) -> dict[str, Cell]:
    """Le celle fluviali delle piene, una per cella: piene sulla stessa cella la condividono."""
    out: dict[str, Cell] = {}
    for f in floods:
        if "2" not in f.thresholds_m3s:
            continue
        key = cell_key(f.river_cell)
        p = point_for_cell(f.river_cell)
        out.setdefault(
            key,
            Cell(
                key=key,
                cell=f.river_cell,
                node=(p[0], p[1]),
                thresholds=dict(f.thresholds_m3s),
                size=size_class(f.thresholds_m3s["2"]),
            ),
        )
    return out


def area(found: Mapping[str, Cell], margin: float = 0.1) -> Area:
    """Nord, ovest, sud, est intorno alle celle, con ``margin`` gradi."""
    lons = [c.cell[0] for c in found.values()]
    lats = [c.cell[1] for c in found.values()]
    return (
        round(max(lats) + margin, 3),
        round(min(lons) - margin, 3),
        round(min(lats) - margin, 3),
        round(max(lons) + margin, 3),
    )


# --- i frammenti ----------------------------------------------------------------


@dataclass(frozen=True, slots=True, order=True)
class Shard:
    year: int
    month: int

    @property
    def name(self) -> str:
        return f"{self.year}-{self.month:02d}"

    @property
    def first(self) -> date:
        return date(self.year, self.month, 1)

    @property
    def last(self) -> date:
        return date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])


def plan(years: tuple[int, int], floods: Iterable[Flood]) -> list[Shard]:
    """Tutti i mesi degli anni, prima quelli con una piena nota (e il mese prima,
    da cui partono le corse con anticipo lungo): il punteggio delle piene arriva
    presto, la tabella completa alla fine."""
    first, last = years
    all_ = [Shard(y, m) for y in range(first, last + 1) for m in range(1, 13)]
    flood_months: set[Shard] = set()
    for f in floods:
        d = f.start - timedelta(days=FORECAST_DAYS)
        while d <= f.end:
            flood_months.add(Shard(d.year, d.month))
            d += timedelta(days=1)
    return sorted(all_, key=lambda s: (s not in flood_months, s))


def todo(planned: Sequence[Shard], done: set[str], failures: Mapping[str, int]) -> list[Shard]:
    """I frammenti che mancano; quelli già falliti in fondo, così uno che l'EWDS
    non serve non blocca gli altri (riprovato quando tocca a lui)."""
    missing = [s for s in planned if s.name not in done]
    return sorted(missing, key=lambda s: failures.get(s.name, 0) > 0)


def run_days(year: int, month: int, offered: Iterable[str]) -> list[str]:
    """I giorni che l'EWDS offre per un mese ed esistono in ``year`` (niente 29/2/2003)."""
    last = calendar.monthrange(year, month)[1]
    return sorted({d for d in offered if 1 <= int(d) <= last})


def shard(
    found: Mapping[str, Cell],
    runs: Mapping[str, Mapping[date, npt.ArrayLike]],
    history: Mapping[str, Mapping[date, float]],
) -> dict[str, Any]:
    """Ciò che un mese tiene: per cella le probabilità di ogni corsa e la rianalisi.

    ``runs`` è ``{cella: {corsa: membri (membro, anticipo)}}``, ``history``
    ``{cella: {giorno: m³/s}}``. Un NaN (nessun membro) diventa ``None``.
    """
    out: dict[str, Any] = {}
    for key, c in found.items():
        probabilities: dict[str, Any] = {}
        for run, members in sorted(runs.get(key, {}).items()):
            row: dict[str, Any] = {"members": int(np.atleast_2d(np.asarray(members)).shape[0])}
            for years in PERIODS:
                shares = exceedance_by_lead(members, c.thresholds.get(years))
                row[years] = (
                    None if shares is None else [None if s != s else round(s, 4) for s in shares]
                )
            probabilities[run.isoformat()] = row
        days = {d.isoformat(): round(v, 2) for d, v in sorted(history.get(key, {}).items())}
        if probabilities or days:
            out[key] = {"runs": probabilities, "days": days}
    return out


def shard_names(folder: Path) -> set[str]:
    return {p.stem for p in folder.glob("*.json") if _SHARD.match(p.name)}


def load(folder: Path, planned: Iterable[Shard]) -> dict[str, Any]:
    """I frammenti del piano in ``folder``, uniti: ``{cella: {"runs": …, "days": …}}``."""
    merged: dict[str, Any] = {}
    for s in sorted(planned):
        path = folder / f"{s.name}.json"
        if not path.exists():
            continue
        for key, part in json.loads(path.read_text(encoding="utf-8")).items():
            into = merged.setdefault(key, {"runs": {}, "days": {}})
            into["runs"].update(part["runs"])
            into["days"].update(part["days"])
    return merged


# --- i punteggi -----------------------------------------------------------------


def scored(
    found: Mapping[str, Cell], data: Mapping[str, Any], years: str = "2"
) -> dict[str, list[tuple[int, float, bool]]]:
    """``{classe: [(anticipo, probabilità, accaduto)]}``, e ``"all"``."""
    out: dict[str, list[tuple[int, float, bool]]] = {s: [] for s in (*SIZES, "all")}
    for key, part in data.items():
        c = found.get(key)
        threshold = None if c is None else c.thresholds.get(years)
        if c is None or threshold is None:
            continue
        for run_iso, row in part["runs"].items():
            run = date.fromisoformat(run_iso)
            for k, p in enumerate(row.get(years) or []):
                seen = part["days"].get((run + timedelta(days=k)).isoformat())
                if p is None or seen is None:
                    continue
                pair = (k + 1, float(p), seen >= threshold)
                out.setdefault(c.size, []).append(pair)
                out["all"].append(pair)
    return out


def flood_warnings(
    floods: Iterable[Flood], data: Mapping[str, Any], *, warn_at: float
) -> list[dict[str, Any]]:
    """Per ogni piena nota con ri-previsioni: la probabilità più alta a ogni anticipo.

    All'anticipo ``L`` la corsa del giorno ``d - (L - 1)`` prevede il giorno
    ``d``; le corse sono due a settimana, quindi non ogni anticipo ne ha una:
    ``None``.
    """
    out: list[dict[str, Any]] = []
    for f in floods:
        part = data.get(cell_key(f.river_cell))
        if part is None:
            continue
        best: dict[int, float | None] = {}
        for lead in range(1, FORECAST_DAYS + 1):
            found: list[float] = []
            day = f.start
            while day <= f.end:
                row = part["runs"].get((day - timedelta(days=lead - 1)).isoformat())
                probabilities = None if row is None else row.get("2")
                if probabilities and lead <= len(probabilities):
                    p = probabilities[lead - 1]
                    if p is not None:
                        found.append(float(p))
                day += timedelta(days=1)
            best[lead] = max(found) if found else None
        if all(v is None for v in best.values()):
            continue
        out.append(
            {
                "id": f.id,
                "kind": f.kind,
                "size": size_class(f.thresholds_m3s.get("2")),
                "best_probability": {str(k): v for k, v in best.items()},
                "warned": {str(k): None if v is None else v >= warn_at for k, v in best.items()},
            }
        )
    return out


def results(cfg: SkillConfig, data: Mapping[str, Any]) -> dict[str, Any]:
    found = cells(cfg.floods)
    pairs = scored(found, data)
    runs = {r for part in data.values() for r in part["runs"]}
    warnings = flood_warnings(cfg.floods, data, warn_at=cfg.warn_at)
    return {
        "cells": len(data),
        "runs": len(runs),
        "first_run": min(runs) if runs else None,
        "last_run": max(runs) if runs else None,
        "warn_at": cfg.warn_at,
        "by_size": {
            size: {
                str(lead): s.as_dict()
                for lead, s in by_lead(p, warn_at=cfg.warn_at, bins=cfg.bins).items()
            }
            for size, p in pairs.items()
        },
        "floods": warnings,
        "floods_warned": {
            kind: {
                str(lead): [
                    sum(1 for w in warnings if w["kind"] == kind and w["warned"][str(lead)]),
                    sum(
                        1
                        for w in warnings
                        if w["kind"] == kind and w["warned"][str(lead)] is not None
                    ),
                ]
                for lead in range(1, FORECAST_DAYS + 1)
            }
            for kind in KINDS
        },
    }


# --- il report ------------------------------------------------------------------


def _f(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


_CLASSI = {"large": "grande", "medium": "medio", "small": "piccolo", "all": "tutti"}
_TIPI = {"long": "di fiume", "flash": "improvvise"}


_MISTI = " **Frammenti misti**: la skill non è di nessuna versione."


def report_markdown(doc: Mapping[str, Any]) -> str:
    p = doc["progress"]
    lines = [
        "# Skill delle previsioni GloFAS per anticipo (#808)",
        "",
        "Ri-previsioni GloFAS 4 (`cems-glofas-reforecast`, 11 membri) sulle celle fluviali "
        "delle piene note, contro la rianalisi GloFAS 4; soglia la portata biennale ufficiale "
        f"della cella, allerta da una probabilità di {doc['warn_at']:g}. «Accaduto» è la "
        "rianalisi sopra soglia: il fiume del modello, non un idrometro.",
        "",
        f"**Avanzamento**: {p['done']} frammenti mensili su {p['total']} "
        f"({p['first_year']}-{p['last_year']}).",
    ]
    if doc.get("stopped") == "queue_full":
        lines += ["", "**Coda EWDS piena, riprovo** alla prossima corsa: nessuna richiesta in più."]
    if doc.get("error"):
        lines += ["", f"**Frammento {doc['error']['shard']} fallito**: `{doc['error']['text']}`"]
    if doc.get("fetched"):
        lines += ["", "Scaricati in questa corsa: " + ", ".join(doc["fetched"]) + "."]
    if doc.get("failures"):
        lines += [
            "",
            "Da riprovare: "
            + ", ".join(f"{k} ({v} volte)" for k, v in sorted(doc["failures"].items()))
            + ".",
        ]
    prov = doc.get("provenance")
    if prov:
        lines += [
            "",
            f"**Provenienza**: versione dichiarata `{prov['declared_version']}`, versioni dei "
            f"frammenti {prov['versions'] or '—'}; {prov['with_provenance']} con provenienza, "
            f"{prov['without_provenance']} senza (scritti prima di #978)." + _MISTI * prov["mixed"],
        ]
    if doc["outcome"] == "inconclusive":
        lines += [
            "",
            "Esito **inconclusive**: la tabella sotto è parziale, sui frammenti già scaricati.",
        ]
    r = doc["results"]
    lines += [
        "",
        f"{r['cells']} celle, {r['runs']} corse dal {r['first_run'] or '—'} "
        f"al {r['last_run'] or '—'}.",
        "",
        "## Per classe di fiume e anticipo",
        "",
        "| fiume | anticipo (giorni) | previsioni | eventi | tasso di base | hit rate | FAR "
        "| Brier | BSS |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for size in (*SIZES, "all"):
        for lead, s in r["by_size"].get(size, {}).items():
            lines.append(
                f"| {_CLASSI[size]} | {lead} | {s['forecasts']} | {s['events']} "
                f"| {_f(s['base_rate'])} | {_f(s['hit_rate'])} | {_f(s['false_alarm_ratio'])} "
                f"| {_f(s['brier'])} | {_f(s['brier_skill'])} |"
            )
    every = r["by_size"].get("all", {})
    if every:
        leads = list(every)
        lines += [
            "",
            "## Affidabilità (tutti i fiumi)",
            "",
            "Frequenza osservata per fascia di probabilità prevista (fra parentesi le previsioni).",
            "",
            "| probabilità | " + " | ".join(f"{k} g" for k in leads) + " |",
            "|---|" + "---:|" * len(leads),
        ]
        for i, band in enumerate(every[leads[0]]["reliability"]):
            row = []
            for k in leads:
                b = every[k]["reliability"][i]
                row.append(f"{_f(b['observed_frequency'])} ({b['forecasts']})")
            lines.append(f"| {band['low']:.1f}-{band['high']:.1f} | " + " | ".join(row) + " |")
    lines += [
        "",
        "## Piene note",
        "",
        "| piene | " + " | ".join(f"{k} g" for k in range(1, FORECAST_DAYS + 1)) + " |",
        "|---|" + "---:|" * FORECAST_DAYS,
    ]
    for kind, leads_ in r["floods_warned"].items():
        cols = [f"{w} su {n}" if n else "—" for w, n in leads_.values()]
        lines.append(
            f"| {_TIPI[kind]}: allertate su quelle con una corsa | " + " | ".join(cols) + " |"
        )
    lines += [
        "",
        f"Richieste nella forma EWDS «{doc['form']}», GloFAS {doc['glofas_version']}, "
        f"glofas-ewds {doc['library_version']}.",
        "",
    ]
    return "\n".join(lines)


__all__ = [
    "KINDS",
    "PERIODS",
    "SIZES",
    "Cell",
    "Flood",
    "Shard",
    "SkillConfig",
    "area",
    "cell_key",
    "cells",
    "check_years",
    "config",
    "config_text",
    "flood_warnings",
    "load",
    "parse_years",
    "plan",
    "report_markdown",
    "results",
    "run_days",
    "scored",
    "shard",
    "shard_names",
    "todo",
]
