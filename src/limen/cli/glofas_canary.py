"""``limen glofas-canary`` — l'EWDS accetta ancora la richiesta della produzione,
e i dati che restituisce sono quelli che diciamo? (#808, #978)

Una richiesta minima, una alla volta, sul riquadro piccolo intorno al Po
(``canary`` in ``config/glofas_skill.yaml``), per uno dei tre dataset GloFAS,
**ciascuno verificato a parte** (``LIMEN_GLOFAS_CANARY_DATASET``):

* ``forecast`` (default): la richiesta di `glofas_previsione` (corsa di
  controllo, sette giorni d'anticipo) per la corsa di ieri;
* ``reforecast``: una corsa di controllo delle ri-previsioni, l'ultimo anno
  offerto, il primo giorno che i vincoli pubblici dell'EWDS offrono nel mese;
* ``historical``: un giorno dello storico «intermediate», il più recente
  sicuramente pubblicato.

La forma (``LIMEN_GLOFAS_CANARY_FORM``: ``v4``, ``v5``) si applica solo ai
dataset a cui ``ewds_glofas.FORME`` dice di applicarla: l'adattatore della
previsione non tocca gli altri.

Due domande separate, due risposte:

* **compatibilità della richiesta**: accettata, file leggibile dal lettore
  della produzione, valori finiti a tutti gli anticipi attesi nella cella del
  nodo;
* **versione dei dati restituiti**: l'emissione scritta nel file è quella
  chiesta, e i segni di versione di ``canary.version_markers`` ci sono. Senza
  segni configurati la versione **non si accerta**.

Esito (``outcome``): ``GO`` solo con tutti i criteri verificati; ``NO-GO``
con un'incompatibilità dimostrata sulla corsa giusta (richiesta rifiutata,
file illeggibile, anticipo mancante, valori non finiti dove la corsa ne ha);
``INCONCLUSIVE`` per coda piena, rete, servizio giù, corsa non ancora
pubblicata o antecedente il passaggio a v5, nessun valore nella cella, picco
nullo, emissione diversa o versione non accertata. Un ``INCONCLUSIVE`` si
riprova solo alla corsa successiva del programma: nessun nuovo tentativo qui,
perché l'account EWDS è quello della produzione. Con la forma ``v4`` la
versione dei dati si riporta ma non decide: è il controllo quotidiano della
richiesta di produzione, e non prova v5. ``v5_proven`` è vero solo con la
forma ``v5`` e l'esito GO.

Esce 0 con il report in tutti e tre i casi; 2 senza chiave EWDS o con
variabili non valide. Nessuna chiamata EWDS reale nei test: fixture.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Literal

import glofas_ewds
import numpy as np
import numpy.typing as npt
from glofas_ewds import (
    CONTROL,
    FORECAST_DATASET,
    HISTORICAL_DATASET,
    HISTORY_LATENCY_DAYS,
    REFORECAST_DATASET,
    REFORECAST_YEARS,
    Retriever,
    discharge_series,
    ensemble_members,
    forecast_request,
    historical_request,
    reforecast_members,
    reforecast_request,
)
from glofas_ewds.request import FORECAST_DAYS, REFORECAST_CONTROL

from limen.cli import provenienza
from limen.config.settings import get_settings
from limen.core import glofas_skill as gs
from limen.core import lab_evidence
from limen.core.logging import get_logger
from limen.integrations.copernicus import ewds_glofas

log = get_logger(__name__)

Kind = Literal["forecast", "reforecast", "historical"]
KINDS: tuple[Kind, ...] = ("forecast", "reforecast", "historical")
_UPPER = {"GO": "GO", "NO-GO": "NO-GO", "inconclusive": "INCONCLUSIVE"}


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


@dataclass(frozen=True, slots=True)
class Probe:
    """Una richiesta da provare e ciò che deve restituire."""

    kind: Kind
    dataset: str
    request: dict[str, Any]
    #: L'emissione attesa nel file (UTC), ``None`` se il dataset non ne ha una.
    issued: datetime | None
    #: Gli anticipi attesi in ore; vuoto per lo storico.
    leads_hours: tuple[float, ...]
    #: Il giorno della corsa o dello storico chiesto.
    day: date
    read: Callable[[Path, tuple[float, float]], npt.NDArray[np.float64] | None]


def _read_forecast(path: Path, node: tuple[float, float]) -> npt.NDArray[np.float64] | None:
    return ensemble_members(path, [node]).get(node)


def _reader_reforecast(run: date) -> Callable[[Path, tuple[float, float]], Any]:
    def read(path: Path, node: tuple[float, float]) -> npt.NDArray[np.float64] | None:
        return reforecast_members(path, [node]).get(node, {}).get(run)

    return read


def _reader_history(day: date) -> Callable[[Path, tuple[float, float]], Any]:
    def read(path: Path, node: tuple[float, float]) -> npt.NDArray[np.float64] | None:
        serie = discharge_series([path], [node], start=day, end=day).get(node)
        return None if not serie else np.asarray([serie], dtype=float)

    return read


def _midnight(d: date) -> datetime:
    return datetime.combine(d, time(), UTC)


def forecast_probe(run_day: date, area: Any, form: ewds_glofas.FormaRichiesta) -> Probe:
    base = forecast_request(run_day, area=area, product=CONTROL)
    return Probe(
        "forecast",
        FORECAST_DATASET,
        form.adatta(FORECAST_DATASET, base),
        _midnight(run_day),
        tuple(24.0 * d for d in range(1, FORECAST_DAYS + 1)),
        run_day,
        _read_forecast,
    )


def reforecast_probe(run: date, area: Any, form: ewds_glofas.FormaRichiesta) -> Probe:
    base = reforecast_request(
        run.year, run.month, [f"{run.day:02d}"], area=area, product=REFORECAST_CONTROL
    )
    return Probe(
        "reforecast",
        REFORECAST_DATASET,
        form.adatta(REFORECAST_DATASET, base),
        _midnight(run),
        tuple(24.0 * d for d in range(1, FORECAST_DAYS + 1)),
        run,
        _reader_reforecast(run),
    )


def historical_probe(day: date, area: Any, form: ewds_glofas.FormaRichiesta) -> Probe:
    base = historical_request(
        day.year, day.month, [f"{day.day:02d}"], product="intermediate", area=area
    )
    return Probe(
        "historical",
        HISTORICAL_DATASET,
        form.adatta(HISTORICAL_DATASET, base),
        None,
        (),
        day,
        _reader_history(day),
    )


def _c(name: str, outcome: lab_evidence.Outcome, reason: str = "") -> lab_evidence.Criterion:
    return lab_evidence.Criterion(name, outcome, reason)


def fetch(
    client: Retriever, probe: Probe, node: tuple[float, float]
) -> tuple[list[lab_evidence.Criterion], dict[str, Any]]:
    """Manda la richiesta e legge il file: i criteri della compatibilità e i fatti del file."""
    with tempfile.TemporaryDirectory(prefix="limen-glofas-canary-") as tmp:
        target = Path(tmp) / "canary.nc"
        try:
            client.retrieve(probe.dataset, probe.request, str(target))
        except Exception as exc:
            text = f"{type(exc).__name__}: {str(exc)[:500]}"
            if ewds_glofas.coda_piena(exc):
                why = "coda EWDS piena"
            elif ewds_glofas.non_pubblicata(exc):
                why = "corsa non ancora pubblicata"
            elif ewds_glofas.transitorio(exc):
                why = "rete o servizio EWDS giù"
            else:
                return [_c("request", "NO-GO", f"richiesta rifiutata: {text}")], {
                    "stage": "request",
                    "error": text,
                }
            return [_c("request", "inconclusive", f"{why}: non dice niente sulla forma")], {
                "stage": "request",
                "error": text,
            }
        try:
            facts = ewds_glofas.fatti_file(target)
            values = probe.read(target, node)
        except Exception as exc:
            text = f"{type(exc).__name__}: {str(exc)[:500]}"
            return [
                _c("request", "GO"),
                _c("read", "NO-GO", f"il lettore della produzione non legge il file: {text}"),
            ], {"stage": "read", "error": text}
    return [_c("request", "GO"), _c("read", "GO")], {
        "stage": "read",
        "facts": facts,
        "values": values,
    }


def value_criteria(
    probe: Probe, values: npt.NDArray[np.float64] | None, facts: ewds_glofas.FattiFile
) -> list[lab_evidence.Criterion]:
    """Pure: i valori nella cella del nodo agli anticipi attesi."""
    if values is None or not np.isfinite(values).any():
        return [
            _c(
                "values",
                "inconclusive",
                "nessun valore finito nella cella del nodo: maschera o nodo, non la forma",
            )
        ]
    out: list[lab_evidence.Criterion] = []
    v = np.atleast_2d(values)
    if probe.leads_hours:
        presenti = set(facts.anticipi_ore)
        mancanti = [h for h in probe.leads_hours if presenti and h not in presenti]
        if mancanti or v.shape[-1] < len(probe.leads_hours):
            n = len(mancanti) or len(probe.leads_hours) - v.shape[-1]
            out.append(
                _c("leads", "NO-GO", f"{n} anticipi attesi mancanti su {len(probe.leads_hours)}")
            )
        else:
            finiti = np.isfinite(v[:, : len(probe.leads_hours)]).all(axis=0)
            if not finiti.all():
                ore = [h for h, ok in zip(probe.leads_hours, finiti, strict=True) if not ok]
                out.append(_c("leads", "NO-GO", f"valori non finiti agli anticipi {ore} h"))
            else:
                out.append(_c("leads", "GO"))
    finite = v[np.isfinite(v)]
    if float(np.abs(finite).max()) == 0.0:
        out.append(_c("values", "inconclusive", "picco nullo: non dimostra niente"))
    else:
        out.append(_c("values", "GO"))
    return out


def version_criteria(
    probe: Probe,
    facts: ewds_glofas.FattiFile,
    form: str,
    markers: Mapping[str, str],
) -> tuple[list[lab_evidence.Criterion], bool]:
    """Pure: emissione e versione dei dati. Con la forma ``v4`` si riportano soltanto."""
    decides = form != "v4"
    out: list[lab_evidence.Criterion] = []
    if probe.issued is not None:
        if facts.emissione is None:
            if decides:
                out.append(_c("issued", "inconclusive", "il file non dice l'emissione"))
        elif facts.emissione != probe.issued:
            out.append(
                _c(
                    "issued",
                    "inconclusive",
                    f"emissione nel file {facts.emissione.isoformat()}, "
                    f"chiesta {probe.issued.isoformat()}",
                )
            )
        else:
            out.append(_c("issued", "GO"))
    verified = ewds_glofas.versione_accertata(facts, markers)
    if decides:
        out.append(
            _c("data_version", "GO")
            if verified
            else _c(
                "data_version",
                "inconclusive",
                "versione dei dati non accertata"
                + ("" if markers else f" (nessun segno configurato per «{form}»)"),
            )
        )
    return out, verified


# ECMWF EWDS API (Medium-Range Reforecast, version 5.0):
# https://confluence.ecmwf.int/spaces/CEMS/pages/242067432/EWDS%2BAPI
REFORECAST_V5_FIRST_CYCLE = date(2026, 12, 13)
REFORECAST_V5_VERSION = "version_5_0"


def reforecast_v5_plan(area: Any) -> Probe:
    """Piano documentato; il lettore NetCDF corrente non legge GRIB/zip."""
    reference = REFORECAST_V5_FIRST_CYCLE
    hindcast = reference.replace(year=2022)
    leads = tuple(24.0 * d for d in range(1, FORECAST_DAYS + 1))
    request = {
        "system_version": [REFORECAST_V5_VERSION],
        "product_type": ["control_reforecast"],
        "timespan": ["time_mean"],
        "variable": ["average_river_discharge_in_the_last_24_hours"],
        "year": [str(reference.year)],
        "month": [f"{reference.month:02d}"],
        "day": [f"{reference.day:02d}"],
        "hyear": [str(hindcast.year)],
        "hmonth": [f"{hindcast.month:02d}"],
        "hday": [f"{hindcast.day:02d}"],
        "leadtime_hour": [str(int(h)) for h in leads],
        "data_format": "grib",
        "download_format": "zip",
        "area": list(area),
    }
    return Probe(
        "reforecast",
        REFORECAST_DATASET,
        request,
        _midnight(hindcast),
        leads,
        hindcast,
        _reader_reforecast(hindcast),
    )


def plan(
    kind: Kind,
    form: ewds_glofas.FormaRichiesta,
    now: datetime,
    cfg: gs.Canary,
    offered: list[str] | None = None,
) -> Probe:
    """Pure: la richiesta da provare per ``kind``."""
    if kind == "forecast":
        return forecast_probe(now.date() - timedelta(days=1), cfg.area, form)
    if kind == "reforecast":
        if form.nome == "v5":
            return reforecast_v5_plan(cfg.area)
        year, month = REFORECAST_YEARS[1], now.month
        day = int(sorted(offered or ["01"])[0])
        return reforecast_probe(date(year, month, day), cfg.area, form)
    return historical_probe(now.date() - timedelta(days=HISTORY_LATENCY_DAYS + 1), cfg.area, form)


def before_cutover(probe: Probe, form: str, cfg: gs.Canary) -> bool:
    """Una corsa di previsione antecedente il passaggio non prova la forma nuova."""
    return (
        form != "v4"
        and probe.kind == "forecast"
        and cfg.cutover is not None
        and probe.day < cfg.cutover
    )


def evaluate(
    probe: Probe,
    form: str,
    cfg: gs.Canary,
    fetched: tuple[list[lab_evidence.Criterion], dict[str, Any]] | None,
) -> tuple[list[lab_evidence.Criterion], dict[str, Any]]:
    """Pure: dai risultati della richiesta ai criteri e ai dettagli del report."""
    if fetched is None:
        assert cfg.cutover is not None
        return [
            _c(
                "cutover",
                "inconclusive",
                f"corsa del {probe.day.isoformat()} antecedente il passaggio "
                f"({cfg.cutover.isoformat()}): non chiesta",
            )
        ], {"stage": "plan"}
    criteria, details = fetched
    facts: ewds_glofas.FattiFile | None = details.get("facts")
    if facts is None:
        return criteria, details
    values = details["values"]
    criteria = criteria + value_criteria(probe, values, facts)
    markers = cfg.version_markers.get(form, {})
    vcrit, verified = version_criteria(probe, facts, form, markers)
    criteria += vcrit
    v = None if values is None else np.atleast_2d(values)
    finite = None if v is None else v[np.isfinite(v)]
    return criteria, {
        "stage": "read",
        "file": facts.come_dict(),
        "members_leads": None if v is None else list(v.shape),
        "peak_m3s": round(float(finite.max()), 2) if finite is not None and finite.size else None,
        "data_version": {
            "requested": probe.request.get("system_version"),
            "markers": dict(markers),
            "verified": verified,
        },
    }


def _compat(criteria: list[lab_evidence.Criterion]) -> str:
    outcome, _ = lab_evidence.combine(
        [c for c in criteria if c.name in ("request", "read", "leads", "values")]
    )
    return _UPPER[outcome]


async def run(now: datetime | None = None, client: Retriever | None = None) -> int:
    now = now or datetime.now(UTC)
    cfg = gs.config()
    form_name = os.getenv("LIMEN_GLOFAS_CANARY_FORM", "").strip() or "v4"
    kind_name = os.getenv("LIMEN_GLOFAS_CANARY_DATASET", "").strip() or "forecast"
    form = ewds_glofas.FORME.get(form_name)
    kind = next((k for k in KINDS if k == kind_name), None)
    if form is None or kind is None:
        log.error("glofas_canary.not_runnable", form=form_name, dataset=kind_name)
        return 2
    copernicus = get_settings().copernicus
    offered = (
        await ewds_glofas.giorni_offerti(copernicus.ewds_url, now.month)
        if kind == "reforecast" and form.nome != "v5"
        else None
    )
    probe = plan(kind, form, now, cfg.canary, offered)
    # #1044: la documentazione API conferma GRIB/zip; il lettore presente
    # legge NetCDF. Non inviare una richiesta che non possiamo verificare.
    reforecast_blocked = kind == "reforecast" and form.nome == "v5"
    skip = reforecast_blocked or before_cutover(probe, form.nome, cfg.canary)
    if client is None and not skip:
        if copernicus.ewds_key is None or not copernicus.attivo:
            log.error("glofas_canary.manca_chiave", hint="imposta COPERNICUS__EWDS_KEY")
            return 2
        client = ewds_glofas.nuovo_client(
            copernicus.ewds_url, copernicus.ewds_key.get_secret_value()
        )
    # Una richiesta piccola, una sola: niente timeout, che la lascerebbe nella
    # coda dell'account condiviso con la produzione, e niente nuovo tentativo.
    fetched = (
        None
        if skip or client is None
        else await asyncio.to_thread(fetch, client, probe, cfg.canary.node)
    )
    if reforecast_blocked:
        reason = (
            "ciclo di riferimento non ancora raggiunto"
            if now.date() < REFORECAST_V5_FIRST_CYCLE
            else "formato GRIB/zip documentato; lettore e prova di provenienza v5 non disponibili"
        )
        criteria = [_c("reforecast_v5_reader", "inconclusive", reason)]
        details: dict[str, Any] = {
            "stage": "plan",
            "reference_cycle": REFORECAST_V5_FIRST_CYCLE.isoformat(),
            "data_version": {
                "requested": REFORECAST_V5_VERSION,
                "markers": {},
                "verified": False,
            },
        }
    else:
        criteria, details = evaluate(probe, form.nome, cfg.canary, fetched)
    outcome, reasons = lab_evidence.combine(criteria)
    upper = _UPPER[outcome]
    doc: dict[str, Any] = {
        "outcome": upper,
        **{k: v for k, v in details.items() if k != "facts" and k != "values"},
        "request_compatibility": _compat(criteria) if fetched is not None else None,
        "v5_proven": form.nome == "v5" and upper == "GO",
        "retry": "alla prossima corsa del programma" if upper == "INCONCLUSIVE" else None,
        "run": probe.day.isoformat(),
        "form": form.nome,
        "dataset": probe.dataset,
        "dataset_kind": probe.kind,
        "request": probe.request,
        "expected": {
            "issued_utc": None if probe.issued is None else probe.issued.isoformat(),
            "leads_hours": list(probe.leads_hours),
            "node": list(cfg.canary.node),
        },
        "glofas_ewds": glofas_ewds.__version__,
        # Sotto `gate`: l'esito lo decide il decisore AI (`lab_review.declares_gate`).
        "gate": {"outcome": upper},
    }
    doc["evidence"] = lab_evidence.evidence(
        check=f"glofas-canary:{probe.kind}:{form.nome}",
        window_from=_midnight(probe.day),
        window_to=_midnight(probe.day) + timedelta(days=1),
        civil_days="UTC",
        config=[{"file": "glofas_skill.yaml", "sha256": _sha(gs.config_text())}],
        release={
            "glofas_ewds": glofas_ewds.__version__,
            "commit": provenienza.provenienza()["commit"],
        },
        data={
            "dataset": probe.dataset,
            "requested_version": probe.request.get("system_version"),
            "data_version": details.get("data_version"),
            "issued_utc": details.get("file", {}).get("issued_utc"),
        },
        counts={"requests": 0 if fetched is None else 1},
        coverage={"leads_expected": len(probe.leads_hours), "node": list(cfg.canary.node)},
        exclusions=[],
        criteria=criteria,
    )
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"glofas_canary_{probe.kind}_{form.nome}_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", report_body(doc, reasons))
    log.info(
        "glofas_canary.done", outcome=upper, dataset=probe.kind, form=form.nome, report=str(report)
    )
    return 0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_VERDICT = {
    "GO": "richiesta accettata, file letto, valori e versione verificati",
    "NO-GO": "incompatibilità dimostrata sulla corsa chiesta",
    "INCONCLUSIVE": "l'evidenza non basta: niente è provato, né in un senso né nell'altro",
}


def report_body(doc: Mapping[str, Any], reasons: list[str]) -> str:
    lines = [
        f"# Compatibilità GloFAS · {doc['dataset_kind']} · forma {doc['form']} (#808, #978)",
        "",
        f"**{doc['outcome']}**: {_VERDICT[doc['outcome']]}.",
        *([""] + [f"- {r}" for r in reasons] if reasons else []),
        "",
        f"`{doc['dataset']}`, giorno {doc['run']}, nodo {doc['expected']['node']}, "
        f"emissione attesa {doc['expected']['issued_utc'] or '—'}, "
        f"anticipi attesi {doc['expected']['leads_hours'] or '—'} h.",
        "",
        f"- Compatibilità della richiesta: {doc['request_compatibility'] or 'non provata'}",
    ]
    dv = doc.get("data_version")
    if dv is not None:
        lines.append(
            f"- Versione dei dati: chiesta {dv['requested']}, "
            f"{'accertata' if dv['verified'] else 'non accertata'} "
            f"(segni: {dv['markers'] or 'nessuno configurato'})"
        )
    lines.append(f"- v5 provata: {'sì' if doc['v5_proven'] else 'no'}")
    if doc.get("retry"):
        lines.append(f"- Nuovo tentativo: {doc['retry']}")
    if "error" in doc:
        lines += ["", f"Errore ({doc['stage']}): `{doc['error']}`"]
    f = doc.get("file")
    if f:
        lines += [
            "",
            f"Nel file: emissione {f['issued_utc'] or '—'}, anticipi {f['leads_hours'] or '—'} h, "
            f"membri e anticipi {doc['members_leads']}, picco {doc['peak_m3s']} m³/s.",
            "",
            "Attributi che possono dire la versione:",
            "",
            *[f"- `{k}`: {v}" for k, v in sorted(f["attributes"].items())],
        ]
    lines += ["", "Richiesta:", "", "```json", json.dumps(doc["request"], indent=2), "```", ""]
    return "\n".join(lines)


__all__ = [
    "KINDS",
    "Probe",
    "before_cutover",
    "evaluate",
    "fetch",
    "forecast_probe",
    "historical_probe",
    "plan",
    "reforecast_probe",
    "report_body",
    "run",
    "value_criteria",
    "version_criteria",
]
