"""L'archivio delle corse emesse: la pioggia come fu prevista, per corsa (#855).

L'istanza Open-Meteo propria serve una corsa precisa con ``run=`` su
``/v1/forecast``, leggendola dal bucket (``data_run/<modello>/AAAA/MM/GG/HHMMZ``),
ma il bucket la tiene per circa tre mesi: misurato il 7/12/2026, la corsa più
vecchia servita era del 5/9/2026. ``precipitation_previous_dayN`` invece
l'istanza non lo serve (200 tutto ``null``). I backtest che vogliono la pioggia
emessa oltre quella finestra dipendono quindi dall'API pubblica, che è solo
per uso non commerciale: questo archivio tiene in proprio, ai nodi del
reticolo Italia a 0,25°, le prime ore di ogni corsa.

Un file per (modello, corsa): ``<radice>/<modello>/AAAA/MM/GG/HHMMZ.json.gz``.

- **Solo aggiunte.** Un nodo già scritto non si riscrive: si chiedono solo i
  nodi che mancano, e il file nuovo è l'unione.
- **Atomico.** Si scrive in un file temporaneo nella stessa cartella e si
  rinomina; un lock per modello serializza due scrittori.
- **Idempotente** su (modello, corsa, nodo): rilanciato, non chiede niente.
- **Mancante non è zero.** Un nodo la cui serie è tutta ``null`` non entra.
- **Niente retrodatazione.** Ogni scrittura registra quando è stata fatta
  (``retrieved_at``): la prima dice quando Limen ha visto la corsa.
"""

from __future__ import annotations

import fcntl
import gzip
import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import httpx
from tenacity import RetryError

from limen.config.percorsi import radice_dati
from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import timed_get

log = get_logger(__name__)

SCHEMA = 1
VARIABLE = "precipitation"

#: Il riquadro Italia del PoC #853 (lon 6-19, lat 35-47,5) sul reticolo nativo
#: di ECMWF IFS 0,25°: 53 x 51 = 2.703 nodi. Ci cadono sopra i nodi FWI
#: (reticolo globale a 0,25°) e quelli che ``pioggia_emessa`` aggancia a IFS.
ITALY_BBOX = (6.0, 35.0, 19.0, 47.5)
GRID_STEP_DEG = 0.25

#: Le corse dei modelli sincronizzati cadono ogni 6 ore (00/06/12/18 UTC).
RUN_STEP_HOURS = 6

_UNAVAILABLE_MARKERS = ("modelRunUnavailable", "run is not available")

_DEGRADATION_EXC: tuple[type[BaseException], ...] = (
    httpx.HTTPError,
    RetryError,
    TimeoutError,
    OSError,
    ValueError,
)

Node = tuple[float, float]


def archive_root() -> Path:
    """``OPENMETEO__RUN_ARCHIVE_DIR``, o ``$DATA_ROOT/archivio/meteo-corse``."""
    configured = get_settings().openmeteo.run_archive_dir
    return Path(configured) if configured else radice_dati() / "archivio" / "meteo-corse"


def grid_nodes(
    bbox: tuple[float, float, float, float] = ITALY_BBOX, step: float = GRID_STEP_DEG
) -> list[Node]:
    """I nodi del reticolo nel riquadro, contati in passi interi per non
    accumulare l'errore della somma di float."""
    min_lon, min_lat, max_lon, max_lat = bbox
    n_lon = round((max_lon - min_lon) / step)
    n_lat = round((max_lat - min_lat) / step)
    return [
        (round(min_lon + i * step, 4), round(min_lat + j * step, 4))
        for j in range(n_lat + 1)
        for i in range(n_lon + 1)
    ]


def nearest_node(lon: float, lat: float) -> Node:
    """Il nodo del reticolo più vicino; fuori dal riquadro torna un nodo non archiviato."""
    min_lon, min_lat = ITALY_BBOX[:2]
    return (
        round(min_lon + round((lon - min_lon) / GRID_STEP_DEG) * GRID_STEP_DEG, 4),
        round(min_lat + round((lat - min_lat) / GRID_STEP_DEG) * GRID_STEP_DEG, 4),
    )


def node_key(node: Node) -> str:
    return f"{node[0]:.4f},{node[1]:.4f}"


def run_path(root: Path, model: str, run: datetime) -> Path:
    run = run.astimezone(UTC)
    return root / model / run.strftime("%Y/%m/%d") / f"{run:%H%M}Z.json.gz"


def candidate_runs(now: datetime, lookback_hours: int) -> list[datetime]:
    """Le corse da cercare, dalla più vecchia: ogni 6 ore fino a ``now``."""
    now = now.astimezone(UTC)
    last = now.replace(minute=0, second=0, microsecond=0)
    last -= timedelta(hours=last.hour % RUN_STEP_HOURS)
    first = now - timedelta(hours=lookback_hours)
    out: list[datetime] = []
    run = last
    while run >= first:
        out.append(run)
        run -= timedelta(hours=RUN_STEP_HOURS)
    return out[::-1]


@dataclass
class ArchivedRun:
    """Una corsa archiviata: l'ora d'inizio, il passo orario, una serie per nodo."""

    model: str
    run: datetime
    start: str
    nodes: dict[str, list[float | None]]
    retrievals: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "model": self.model,
            "run": self.run.strftime("%Y-%m-%dT%H:%MZ"),
            "variable": VARIABLE,
            "unit": "mm",
            "step_hours": 1,
            "start": self.start,
            "retrievals": self.retrievals,
            "nodes": self.nodes,
        }


def read_run(root: Path, model: str, run: datetime) -> ArchivedRun | None:
    """La corsa archiviata, o ``None`` se non c'è o il file non si legge."""
    path = run_path(root, model, run)
    if not path.exists():
        return None
    try:
        doc = json.loads(gzip.decompress(path.read_bytes()))
        return ArchivedRun(
            model=doc["model"],
            run=run.astimezone(UTC),
            start=doc["start"],
            nodes=doc["nodes"],
            retrievals=doc.get("retrievals", []),
        )
    except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
        log.warning("run_archive.unreadable", path=str(path), error=str(exc))
        return None


@contextmanager
def _model_lock(root: Path, model: str) -> Iterator[None]:
    folder = root / model
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _atomic_write(path: Path, payload: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write_run(
    root: Path,
    model: str,
    run: datetime,
    *,
    start: str,
    series: dict[Node, list[float | None]],
    source: str,
    retrieved_at: datetime,
) -> int:
    """Aggiunge alla corsa i nodi che non ha ancora; restituisce quanti.

    Un file illeggibile si sposta di lato (``.corrupt``) invece di sparire.
    Un ``start`` diverso da quello già scritto è un errore: le serie non
    sarebbero più allineate per ora.
    """
    path = run_path(root, model, run)
    with _model_lock(root, model):
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = read_run(root, model, run)
        if existing is None and path.exists():
            quarantine = path.with_name(f"{path.name}.{retrieved_at:%Y%m%dT%H%M%S}.corrupt")
            shutil.move(path, quarantine)
            log.warning("run_archive.quarantined", path=str(quarantine))
        if existing is None:
            existing = ArchivedRun(model=model, run=run.astimezone(UTC), start=start, nodes={})
        elif existing.start != start:
            raise ValueError(
                f"{model} {run:%Y-%m-%dT%H:%MZ}: inizio {start} diverso da {existing.start}"
            )
        added = {
            node_key(n): v
            for n, v in series.items()
            if node_key(n) not in existing.nodes and any(x is not None for x in v)
        }
        if not added:
            return 0
        existing.nodes.update(added)
        existing.retrievals.append(
            {
                "retrieved_at": retrieved_at.astimezone(UTC).isoformat(timespec="seconds"),
                "nodes": len(added),
                "source": source,
            }
        )
        body = json.dumps(existing.to_json(), separators=(",", ":"), sort_keys=True)
        _atomic_write(path, gzip.compress(body.encode(), compresslevel=9, mtime=0))
        return len(added)


def prune(root: Path, model: str, *, older_than: datetime, dry_run: bool = False) -> list[Path]:
    """Le corse più vecchie di ``older_than``, tolte (o solo elencate)."""
    removed: list[Path] = []
    folder = root / model
    if not folder.exists():
        return removed
    with _model_lock(root, model):
        for path in sorted(folder.glob("*/*/*/*Z.json.gz")):
            try:
                run = datetime.strptime(
                    f"{path.parent.parent.parent.name}{path.parent.parent.name}"
                    f"{path.parent.name}{path.name[:4]}",
                    "%Y%m%d%H%M",
                ).replace(tzinfo=UTC)
            except ValueError:
                continue
            if run >= older_than:
                continue
            removed.append(path)
            if not dry_run:
                path.unlink()
        if not dry_run:
            for day in sorted(folder.glob("*/*/*"), reverse=True):
                for d in (day, day.parent, day.parent.parent):
                    if d.is_dir() and not any(d.iterdir()):
                        d.rmdir()
    return removed


RunStatus = Literal["complete", "archived", "unavailable", "degraded"]


@dataclass(frozen=True)
class RunOutcome:
    model: str
    run: datetime
    status: RunStatus
    nodes_added: int = 0
    #: La corsa si riscrive intera: i byte scritti sono la dimensione del file.
    bytes_written: int = 0


def _series(point: dict[str, Any]) -> tuple[str, list[float | None]] | None:
    hourly = point.get("hourly") or {}
    times = hourly.get("time") or []
    values = hourly.get(VARIABLE) or []
    if not times or not values:
        return None
    return times[0], [None if v is None else float(v) for v in values]


async def fetch_run(
    url: str,
    model: str,
    run: datetime,
    nodes: list[Node],
    *,
    hours: int,
    client: httpx.AsyncClient | None = None,
    batch_size: int = 100,
) -> tuple[str, dict[Node, list[float | None]]] | Literal["unavailable"] | None:
    """La corsa ai nodi chiesti, oppure ``"unavailable"`` se l'istanza non la
    ha (non ancora pubblicata, o già uscita dal bucket), oppure ``None`` se la
    richiesta è fallita. Una lettura: degrada, non solleva."""
    http = client if client is not None else await SharedHttpClient.get()
    base = {
        "hourly": VARIABLE,
        "models": model,
        "run": run.astimezone(UTC).strftime("%Y-%m-%dT%H:%M"),
        "forecast_hours": str(hours),
        "timezone": "UTC",
        "cell_selection": "nearest",
    }
    start: str | None = None
    out: dict[Node, list[float | None]] = {}
    for i in range(0, len(nodes), batch_size):
        batch = nodes[i : i + batch_size]
        params = {
            **base,
            "latitude": ",".join(f"{lat:.4f}" for _, lat in batch),
            "longitude": ",".join(f"{lon:.4f}" for lon, _ in batch),
        }
        try:
            resp = await timed_get(url, client=http, params=params, call="run_archive")
            # Con più coordinate l'istanza 1.6.0 risponde in streaming, e una
            # corsa assente arriva come 200 con un testo che non è JSON:
            # «Unexpected error while streaming data: modelRunUnavailable(…)».
            # Con una coordinata sola è un 400 JSON «… run is not available».
            if any(marker in resp.text for marker in _UNAVAILABLE_MARKERS):
                return "unavailable"
            payload = resp.json()
        except _DEGRADATION_EXC as exc:
            log.warning(
                "integration.degraded",
                label="run_archive",
                model=model,
                run=base["run"],
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return None
        if resp.status_code >= 400 or (isinstance(payload, dict) and payload.get("error")):
            reason = str(payload.get("reason", "")) if isinstance(payload, dict) else ""
            log.warning(
                "integration.degraded",
                label="run_archive",
                model=model,
                run=base["run"],
                status=resp.status_code,
                reason=reason,
            )
            return None
        points = payload if isinstance(payload, list) else [payload]
        if len(points) != len(batch):
            log.warning(
                "integration.degraded",
                label="run_archive",
                model=model,
                run=base["run"],
                error="batch_size_mismatch",
            )
            return None
        for node, point in zip(batch, points, strict=True):
            parsed = _series(point) if isinstance(point, dict) else None
            if parsed is None:
                continue
            first, values = parsed
            if start is None:
                start = first
            if first == start:
                out[node] = values
    if start is None:
        return None
    return start, out


async def archive_runs(
    *,
    url: str,
    root: Path,
    models: list[str],
    nodes: list[Node],
    hours: int,
    lookback_hours: int,
    now: datetime,
    client: httpx.AsyncClient | None = None,
) -> list[RunOutcome]:
    """Archivia le corse degli ultimi ``lookback_hours`` che mancano.

    Una corsa già completa ai nodi chiesti non si richiede: il giro
    quotidiano costa una richiesta per corsa nuova, non per corsa vista.
    """
    outcomes: list[RunOutcome] = []
    for model in models:
        for run in candidate_runs(now, lookback_hours):
            existing = read_run(root, model, run)
            have = set(existing.nodes) if existing else set()
            missing = [n for n in nodes if node_key(n) not in have]
            if not missing:
                outcomes.append(RunOutcome(model, run, "complete"))
                continue
            fetched = await fetch_run(url, model, run, missing, hours=hours, client=client)
            if fetched == "unavailable":
                outcomes.append(RunOutcome(model, run, "unavailable"))
                continue
            if fetched is None:
                outcomes.append(RunOutcome(model, run, "degraded"))
                continue
            start, series = fetched
            added = write_run(
                root,
                model,
                run,
                start=start,
                series=series,
                source=url,
                retrieved_at=datetime.now(UTC),
            )
            size = run_path(root, model, run).stat().st_size if added else 0
            log.info("run_archive.archived", model=model, run=run.isoformat(), nodes=added)
            outcomes.append(RunOutcome(model, run, "archived", added, size))
    return outcomes
