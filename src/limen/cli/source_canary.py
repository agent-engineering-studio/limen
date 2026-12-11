"""``limen source-canary`` — le fonti che tengono ferme delle issue sono tornate?

Il 503 dell'ImageServer dell'EEA blocca il catalogo dei layer e la prova di
ripetibilità di ``imageserver-export``; il token CLMS che risponde con una
pagina nginx 403 a ogni richiesta blocca l'archivio EGMS (``egms-client``) e
la misura dei movimenti di ``limen-core``. Invece di riprovare a mano, il
laboratorio sonda ogni giorno le fonti di ``config/source_canary.yaml`` e
scrive l'esito con le issue che una fonte tornata sblocca.

``LIMEN_SOURCE_CANARY_SOURCE`` sceglie una fonte (vuoto: tutte). Per ogni
sonda una richiesta sola, senza ritentare (``max_attempts=1``): domani si
riprova. Esito: ``GO`` se ogni sonda risponde come deve; ``NO-GO`` se una
risponde e la risposta dice che la fonte non c'è (5xx, pagina di
manutenzione, pagina al posto del JSON); ``INCONCLUSIVE`` se la rete non ha
risposto, perché allora non si sa niente della fonte.

Esce 0 con il report in tutti e tre i casi, 2 con una fonte sconosciuta.
Nei test nessuna chiamata reale: un trasporto finto.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from pydantic import BaseModel, ConfigDict

from limen.cli import provenienza
from limen.core import lab_evidence
from limen.core.logging import get_logger
from limen.integrations._http import fetch_with_retry

log = get_logger(__name__)

Expect = Literal["arcgis_json", "page", "json_answer"]
_UPPER = {"GO": "GO", "NO-GO": "NO-GO", "inconclusive": "INCONCLUSIVE"}
_MAINTENANCE = "temporary disruption"


class Probe(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    method: Literal["GET", "POST"] = "GET"
    url: str
    params: dict[str, str] = {}
    form: dict[str, str] = {}
    expect: Expect


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str
    unblocks: tuple[str, ...]
    probes: tuple[Probe, ...]


class CanaryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    timeout_s: float
    sources: dict[str, Source]


def config_text() -> str:
    return resources.files("limen.config").joinpath("source_canary.yaml").read_text("utf-8")


@cache
def config() -> CanaryConfig:
    return CanaryConfig.model_validate(yaml.safe_load(config_text()))


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


def judge(expect: Expect, response: httpx.Response) -> lab_evidence.Criterion:
    """Pure: la risposta di una sonda contro quello che ``expect`` chiede."""
    status = response.status_code
    body = _json(response)
    page = body is None
    maintenance = page and _MAINTENANCE in response.text[:2000].lower()

    def no(reason: str) -> lab_evidence.Criterion:
        return lab_evidence.Criterion("", "NO-GO", f"HTTP {status}: {reason}")

    if expect == "json_answer":
        if page:
            return no(
                "pagina di manutenzione"
                if maintenance
                else "una pagina al posto di una risposta JSON: l'endpoint rifiuta ogni richiesta"
            )
        return lab_evidence.Criterion("", "GO", f"HTTP {status} con una risposta JSON")
    if status >= 500:
        return no("la fonte non è disponibile")
    if maintenance:
        return no("pagina di manutenzione")
    if status != 200:
        return no("risposta inattesa")
    if expect == "arcgis_json":
        if page:
            return no("una pagina al posto della descrizione del layer")
        if not isinstance(body, dict) or "error" in body:
            return no("errore ArcGIS al posto della descrizione del layer")
    return lab_evidence.Criterion("", "GO", f"HTTP {status}")


async def probe(
    p: Probe, timeout_s: float, client: httpx.AsyncClient | None = None
) -> tuple[lab_evidence.Criterion, int | None]:
    """Una richiesta, senza ritentare: il criterio e lo stato HTTP."""
    kwargs: dict[str, Any] = {"timeout": timeout_s}
    if p.params:
        kwargs["params"] = p.params
    if p.form:
        kwargs["data"] = p.form
    try:
        response = await fetch_with_retry(p.method, p.url, client=client, max_attempts=1, **kwargs)
    except httpx.HTTPStatusError as exc:
        response = exc.response
    except httpx.HTTPError as exc:
        return (
            lab_evidence.Criterion(
                p.name, "inconclusive", f"nessuna risposta ({type(exc).__name__})"
            ),
            None,
        )
    c = judge(p.expect, response)
    return lab_evidence.Criterion(p.name, c.outcome, c.reason), response.status_code


async def check_source(
    name: str, source: Source, timeout_s: float, client: httpx.AsyncClient | None = None
) -> dict[str, Any]:
    criteria: list[lab_evidence.Criterion] = []
    probes: list[dict[str, Any]] = []
    for p in source.probes:
        c, status = await probe(p, timeout_s, client)
        criteria.append(lab_evidence.Criterion(f"{name}.{p.name}", c.outcome, c.reason))
        probes.append(
            {
                "name": p.name,
                "url": p.url,
                "outcome": _UPPER[c.outcome],
                "status": status,
                "reason": c.reason,
            }
        )
    outcome, _ = lab_evidence.combine(criteria)
    return {
        "label": source.label,
        "outcome": _UPPER[outcome],
        "back": outcome == "GO",
        "unblocks": list(source.unblocks),
        "probes": probes,
        "_criteria": criteria,
    }


async def run(now: datetime | None = None, client: httpx.AsyncClient | None = None) -> int:
    now = now or datetime.now(UTC)
    cfg = config()
    chosen = os.getenv("LIMEN_SOURCE_CANARY_SOURCE", "").strip()
    if chosen and chosen not in cfg.sources:
        log.error("source_canary.unknown_source", source=chosen, known=sorted(cfg.sources))
        return 2
    names = [chosen] if chosen else list(cfg.sources)
    results = {n: await check_source(n, cfg.sources[n], cfg.timeout_s, client) for n in names}
    criteria = [c for r in results.values() for c in r.pop("_criteria")]
    outcome, reasons = lab_evidence.combine(criteria)
    upper = _UPPER[outcome]
    doc: dict[str, Any] = {
        "outcome": upper,
        "sources": results,
        "back": sorted(n for n, r in results.items() if r["back"]),
        "can_resume": sorted({i for r in results.values() if r["back"] for i in r["unblocks"]}),
        "still_blocked": sorted(
            {i for r in results.values() if not r["back"] for i in r["unblocks"]}
        ),
        # Sotto `gate`: l'esito lo registra il decisore AI (`lab_review.declares_gate`).
        "gate": {"outcome": upper},
    }
    doc["evidence"] = lab_evidence.evidence(
        check="source-canary:" + (chosen or "all"),
        window_from=now,
        window_to=now,
        civil_days="UTC",
        config=[{"file": "source_canary.yaml", "sha256": _sha(config_text())}],
        release={"commit": provenienza.provenienza()["commit"]},
        data={"sources": names},
        counts={"requests": sum(len(cfg.sources[n].probes) for n in names)},
        coverage={"sources": len(names)},
        exclusions=[],
        criteria=criteria,
    )
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"source_canary_{chosen or 'all'}_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", report_body(doc, reasons))
    log.info("source_canary.done", outcome=upper, back=doc["back"], report=str(report))
    return 0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_VERDICT = {
    "GO": "le fonti rispondono: il lavoro fermo si può riprendere",
    "NO-GO": "almeno una fonte risponde ancora senza i dati",
    "INCONCLUSIVE": "la rete non ha risposto: della fonte non si sa niente",
}


def report_body(doc: dict[str, Any], reasons: list[str]) -> str:
    lines = [
        "# Fonti che tengono ferme delle issue",
        "",
        f"**{doc['outcome']}**: {_VERDICT[doc['outcome']]}.",
        *([""] + [f"- {r}" for r in reasons] if reasons else []),
        "",
    ]
    for r in doc["sources"].values():
        lines += [f"## {r['label']}: {r['outcome']}", ""]
        lines += [
            f"- `{p['name']}` {p['url']}: {p['outcome']}"
            f" (HTTP {p['status'] if p['status'] is not None else '—'}) {p['reason']}"
            for p in r["probes"]
        ]
        verbo = "si possono riprendere" if r["back"] else "restano ferme"
        lines += ["", f"Issue che {verbo}: {', '.join(r['unblocks'])}.", ""]
    return "\n".join(lines)


__all__ = ["CanaryConfig", "Probe", "Source", "check_source", "config", "judge", "probe", "run"]
