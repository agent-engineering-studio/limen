"""``limen glofas-skill`` — la skill delle previsioni GloFAS per anticipo (#808).

Una corsa scarica i prossimi frammenti mensili che mancano (al più
``LIMEN_GLOFAS_SKILL_MONTHS``, default ``months_per_run`` di
``config/glofas_skill.yaml``), **una richiesta EWDS alla volta**: per mese la
corsa di controllo, i membri perturbati e la rianalisi sul riquadro delle
celle delle piene note. Li riduce a un JSON per mese in
``$DATA_ROOT/glofas-ewds/reforecast-skill`` (``GLOFAS_EWDS_DATA_DIR`` sposta la
cartella della libreria, come in glofas-ewds) e cancella i NetCDF. Poi rilegge
tutti i frammenti e scrive il report con la tabella per anticipo e classe di
fiume: completa quando ci sono tutti, parziale ed esito ``inconclusive``
finché ne manca uno.

L'account EWDS è **lo stesso della produzione** (`glofas_previsione`): l'8/12/2026
tre richieste rimaste in coda hanno fatto rifiutare la previsione di
produzione. Quindi: una richiesta alla volta, nessun timeout che lasci una
richiesta in coda senza nessuno ad aspettarla, e alla coda piena ci si ferma
(«coda EWDS piena, riprovo») senza ritentare. Un frammento fallito si riprova
alla corsa dopo, in fondo alla fila.

Variabili:

* ``LIMEN_GLOFAS_SKILL_YEARS`` — ``2003-2023`` (default) o un anno;
* ``LIMEN_GLOFAS_SKILL_MONTHS`` — i mesi chiesti per corsa (0: solo il punteggio);
* ``LIMEN_GLOFAS_SKILL_FORM`` — la forma delle richieste EWDS (``v4``, ``v5``).

Esce con 0 (report scritto, anche parziale), 1 (frammento fallito senza
nessun progresso), 2 (configurazione: chiave EWDS assente, variabili).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import glofas_ewds
import numpy as np
import numpy.typing as npt
from glofas_ewds import Retriever, discharge_by_day, download_history, download_reforecast
from glofas_ewds.glofas import reforecast_members

from limen.cli import glofas_canary, provenienza
from limen.config.settings import get_settings
from limen.core import glofas_skill as gs
from limen.core import glofas_v5
from limen.core.logging import get_logger
from limen.integrations.copernicus import ewds_glofas

log = get_logger(__name__)

SUBFOLDER = "reforecast-skill"
OFFERED = "offered-days.json"
FAILURES = "failures.json"
#: Per frammento: dataset, versione chiesta, forma e libreria (#978).
PROVENANCE = "provenance.json"
#: La versione dei frammenti scritti prima di #978, senza provenienza: la
#: sola che glofas-ewds chiedeva allora. Restano nella cartella di sempre;
#: un'altra versione ha la sua sottocartella, e i frammenti non si mescolano.
LEGACY_VERSION = "version_4_0"


def reports_dir() -> Path:
    return Path(os.getenv("LIMEN_REPORTS_DIR", "reports"))


def data_folder(version: str = glofas_ewds.GLOFAS_VERSION) -> Path:
    """La cartella dei frammenti di ``version``: una per versione dei dati."""
    from glofas_ewds.local import data_folder as library_folder

    root = library_folder() / SUBFOLDER
    return root if version == LEGACY_VERSION else root / version


def shard_provenance(form: ewds_glofas.FormaRichiesta, at: datetime) -> dict[str, Any]:
    """Pure: da dove viene un frammento. La forma si applica solo ai dataset che elenca."""
    return {
        "datasets": {
            d: {
                "system_version": glofas_ewds.GLOFAS_VERSION,
                "form_applied": d in form.dataset,
            }
            for d in (glofas_ewds.REFORECAST_DATASET, glofas_ewds.HISTORICAL_DATASET)
        },
        "form": form.nome,
        "glofas_ewds": glofas_ewds.__version__,
        "fetched_at": at.isoformat(),
    }


def provenance_summary(done: set[str], manifest: dict[str, Any]) -> dict[str, Any]:
    """Pure: quante versioni ci sono fra i frammenti fatti, e quanti senza provenienza.

    Un frammento senza provenienza nella cartella di sempre è un v4 di prima
    di #978; fuori da lì non ce n'è. Più di una versione = frammenti misti."""
    versions: set[str] = set()
    without = 0
    for name in done:
        entry = manifest.get(name)
        if entry is None:
            without += 1
            continue
        versions |= {d["system_version"] for d in entry["datasets"].values()}
    declared = glofas_ewds.GLOFAS_VERSION
    legacy = without > 0 and declared == LEGACY_VERSION
    mixed = len(versions | ({LEGACY_VERSION} if legacy else set())) > 1 or (
        without > 0 and not legacy
    )
    return {
        "declared_version": declared,
        "versions": sorted(versions | ({LEGACY_VERSION} if legacy else set())),
        "with_provenance": len(done) - without,
        "without_provenance": without,
        "mixed": mixed,
    }


def _read_json(path: Path) -> dict[str, Any]:
    return dict(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else {}


def _write_json(path: Path, value: Any) -> None:
    """Scrittura atomica: un frammento a metà non passa mai per intero."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def fetch_shard(
    s: gs.Shard,
    found: dict[str, gs.Cell],
    folder: Path,
    *,
    client: Retriever,
    offered: Sequence[str],
) -> dict[str, Any]:
    """Un mese: scarica (una richiesta alla volta), riduce a frammento, cancella i file."""
    days = gs.run_days(s.year, s.month, offered)
    box = gs.area(found)
    nodes = {key: c.node for key, c in found.items()}
    runs: dict[str, dict[date, list[npt.NDArray[np.float64]]]] = {}
    files: list[Path] = []
    try:
        if days:
            for ensemble in (False, True):  # prima la corsa di controllo: membro 0
                path = download_reforecast(
                    folder, s.year, s.month, days, client=client, area=box, ensemble=ensemble
                )
                files.append(path)
                read = reforecast_members(path, list(nodes.values()))
                for key, node in nodes.items():
                    for run, values in read.get(node, {}).items():
                        runs.setdefault(key, {}).setdefault(run, []).append(values)
        history = download_history(folder, s.first, s.last, client=client, area=box)
        files += history
        by_node = discharge_by_day(history, list(nodes.values()), start=s.first, end=s.last)
    finally:
        for path in files:
            path.unlink(missing_ok=True)
    members = {k: {r: np.vstack(v) for r, v in per.items()} for k, per in runs.items()}
    return gs.shard(found, members, {k: by_node.get(n, {}) for k, n in nodes.items()})


async def _offered(url: str, folder: Path, month: int) -> list[str]:
    """I giorni delle ri-previsioni del mese, chiesti una volta sola e tenuti su disco."""
    path = folder / OFFERED
    cache = _read_json(path)
    key = f"{month:02d}"
    if key not in cache:
        cache[key] = await ewds_glofas.giorni_offerti(url, month)
        _write_json(path, cache)
    return list(cache[key])


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw else default


def _blocked_v5_report(now: datetime, cfg: gs.SkillConfig) -> int:
    """Dal ciclo v5 in poi niente richieste senza la prova del canary (#1044).

    Con la prova valida manca ancora un pezzo: le soglie di piena del protocollo
    sono quelle ufficiali di v4, e una portata v5 confrontata con loro non misura
    niente.
    """
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"glofas_skill_{now:%Y%m%dT%H%MZ}"
    problem = glofas_v5.proof_problem(
        glofas_canary.read_proof(),
        glofas_canary.reforecast_v5_fingerprint(cfg.canary),
        now,
        cfg.canary.proof_max_age_days,
    )
    reason = problem or "La prova v5 è valida; mancano le soglie di piena GloFAS v5."
    doc = {
        "protocol": cfg.version,
        "config_sha256": hashlib.sha256(gs.config_text().encode("utf-8")).hexdigest(),
        "outcome": "inconclusive",
        "gate": {"outcome": "inconclusive", "reason": reason},
        "stopped": "reforecast_v5_unverified" if problem else "reforecast_v5_no_thresholds",
        "v5_proof_valid": problem is None,
        "fetched": [],
        "glofas_version": glofas_v5.VERSION,
        "library_version": glofas_ewds.__version__,
        "data_folder": str(data_folder(glofas_v5.VERSION)),
        "requests": 0,
    }
    _write_json(out / f"{name}.metriche.json", doc)
    provenienza.scrivi_report(
        out / f"{name}.md",
        f"# Skill GloFAS (#1044)\n\n**INCONCLUSIVE**: {reason}\n\n"
        "Nessuna richiesta EWDS; i frammenti legacy restano intatti.\n",
    )
    log.info("glofas_skill.reforecast_v5_stopped", reason=reason)
    return 0


async def run(now: datetime | None = None, client: Retriever | None = None) -> int:
    now = now or datetime.now(UTC)
    cfg = gs.config()
    if now.date() >= glofas_v5.FIRST_CYCLE:
        return _blocked_v5_report(now, cfg)
    try:
        years = gs.parse_years(os.getenv("LIMEN_GLOFAS_SKILL_YEARS", ""), cfg.years)
        per_run = _env_int("LIMEN_GLOFAS_SKILL_MONTHS", cfg.months_per_run)
        form = ewds_glofas.FORME[os.getenv("LIMEN_GLOFAS_SKILL_FORM", "").strip() or "v4"]
        if per_run < 0:
            raise ValueError("LIMEN_GLOFAS_SKILL_MONTHS non può essere negativo")
    except (ValueError, KeyError) as exc:
        log.error("glofas_skill.not_runnable", reason=str(exc)[:300])
        return 2
    folder = data_folder()
    folder.mkdir(parents=True, exist_ok=True)
    manifest = _read_json(folder / PROVENANCE)
    planned = gs.plan(years, cfg.floods)
    failures: dict[str, int] = {k: int(v) for k, v in _read_json(folder / FAILURES).items()}
    pending = gs.todo(planned, gs.shard_names(folder), failures)[:per_run]

    copernicus = get_settings().copernicus
    if pending and client is None:
        if copernicus.ewds_key is None or not copernicus.attivo:
            log.error("glofas_skill.manca_chiave", hint="imposta COPERNICUS__EWDS_KEY")
            return 2
        client = ewds_glofas.nuovo_client(
            copernicus.ewds_url, copernicus.ewds_key.get_secret_value()
        )
    found = gs.cells(cfg.floods)
    fetched: list[str] = []
    stopped: str | None = None
    error: dict[str, str] | None = None
    for s in pending:
        assert client is not None
        try:
            offered = await _offered(copernicus.ewds_url, folder, s.month)
            # Nessun asyncio.wait_for: smettere di aspettare lascerebbe la
            # richiesta nella coda dell'account, davanti alla produzione.
            part = await asyncio.to_thread(
                fetch_shard,
                s,
                found,
                folder / "files",
                client=ewds_glofas.con_forma(client, form),
                offered=offered,
            )
        except Exception as exc:
            if ewds_glofas.coda_piena(exc):
                log.warning("glofas_skill.coda_piena", shard=s.name, error=str(exc)[:300])
                stopped = "queue_full"
                break
            failures[s.name] = failures.get(s.name, 0) + 1
            _write_json(folder / FAILURES, failures)
            error = {"shard": s.name, "text": f"{type(exc).__name__}: {str(exc)[:300]}"}
            log.warning("glofas_skill.frammento_fallito", shard=s.name, error=error["text"])
            break
        _write_json(folder / f"{s.name}.json", part)
        manifest[s.name] = shard_provenance(form, datetime.now(UTC))
        _write_json(folder / PROVENANCE, manifest)
        if failures.pop(s.name, None) is not None:
            _write_json(folder / FAILURES, failures)
        fetched.append(s.name)
        log.info("glofas_skill.frammento", shard=s.name, celle=len(part))

    done = gs.shard_names(folder) & {s.name for s in planned}
    data = gs.load(folder, planned)
    complete = len(done) == len(planned)
    prov = provenance_summary(done, manifest)
    doc: dict[str, Any] = {
        "protocol": cfg.version,
        "config_sha256": hashlib.sha256(gs.config_text().encode("utf-8")).hexdigest(),
        # Una skill su frammenti di versioni diverse non è di nessuna versione.
        "outcome": "complete" if complete and not prov["mixed"] else "inconclusive",
        "provenance": prov,
        "progress": {
            "done": len(done),
            "total": len(planned),
            "first_year": years[0],
            "last_year": years[1],
            "months_per_run": per_run,
        },
        "fetched": fetched,
        "stopped": stopped,
        "error": error,
        "failures": {k: v for k, v in failures.items() if k not in done},
        "form": form.nome,
        "glofas_version": glofas_ewds.GLOFAS_VERSION,
        "library_version": glofas_ewds.__version__,
        "data_folder": str(folder),
        "warn_at": cfg.warn_at,
        "results": gs.results(cfg, data),
    }
    out = reports_dir()
    out.mkdir(parents=True, exist_ok=True)
    name = f"glofas_skill_{now:%Y%m%dT%H%MZ}"
    (out / f"{name}.metriche.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = provenienza.scrivi_report(out / f"{name}.md", gs.report_markdown(doc))
    log.info(
        "glofas_skill.done",
        report=str(report),
        done=len(done),
        total=len(planned),
        fetched=len(fetched),
        stopped=stopped,
    )
    return 1 if error is not None and not fetched else 0
