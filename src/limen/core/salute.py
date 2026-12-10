"""Le regole della pagina «Salute» (#408): quando una fonte è in errore, quale
pericolo ne risente, come si legge un passo del notturno.

Pure: niente database. La route le traduce, i repo portano i dati.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cache
from importlib import resources
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from limen.core import weather_canary
from limen.core.models.hazard import HazardType
from limen.data.repos.job_runs_repo import JobRun
from limen.data.repos.salute_repo import Misurate, RigaFonte
from limen.integrations.salute import FONTI

StatoPasso = Literal["ok", "avviso", "errore", "saltato", "in_corso"]


def in_errore(ultimo_ok: datetime | None, ultimo_errore: datetime | None) -> bool:
    """L'ultimo esito è un errore: un 429 persistente non ha un successo dopo."""
    return ultimo_errore is not None and (ultimo_ok is None or ultimo_errore > ultimo_ok)


def fonte_nota(fonte: str) -> bool:
    """Una fonte che la pagina conosce: le altre non hanno storico."""
    return fonte in FONTI


def cause(pericolo: HazardType, fonti_in_errore: Iterable[str]) -> list[str]:
    """Le fonti in errore da cui dipende il pericolo, per nome: le dinamiche sole."""
    return [
        FONTI[f].nome
        for f in sorted(fonti_in_errore)
        if f in FONTI and pericolo in FONTI[f].pericoli and not FONTI[f].statica
    ]


def passo(run: JobRun) -> tuple[StatoPasso, str | None]:
    """Lo stato di un passo di ``job_runs`` e una nota leggibile, senza segreti."""
    m = run.metrics
    if run.finished_at is None:
        return "in_corso", None
    if run.status == "skipped":
        return "saltato", _testo(m.get("reason"))
    if run.status == "error" or m.get("status") == "error":
        return "errore", _testo(run.error or m.get("error_type"))
    if m.get("avviso"):
        avvisi = m.get("avvisi")
        nota = "; ".join(map(str, avvisi)) if isinstance(avvisi, list) else None
        return "avviso", nota or _durata(m)
    return "ok", _durata(m)


#: I conteggi del lotto meteo (#854) che la nota di un passo riporta, se ci sono.
_CONTEGGI = (
    ("runs_archived", "corse archiviate"),
    ("runs_skipped", "già presenti"),
    ("runs_failed", "fallite"),
    ("runs_pruned", "potate"),
    ("bytes_written", "byte scritti"),
)


def _durata(m: Mapping[str, object]) -> str | None:
    """Durata sul tetto e conteggi, per i passi che dichiarano un tetto (``timeout_s``).

    Serve a tarare i tetti sulle durate vere: senza la durata accanto, un
    tetto di un'ora non dice se il compito ne usa un minuto o cinquantanove.
    """
    timeout, durata = m.get("timeout_s"), m.get("duration_s")
    if not isinstance(timeout, (int, float)) or not isinstance(durata, (int, float)):
        return None
    parti = [f"{durata:g} s su {timeout:g} s"]
    parti += [f"{m[k]} {nome}" for k, nome in _CONTEGGI if isinstance(m.get(k), int)]
    return "; ".join(parti)


def _testo(x: object) -> str | None:
    return str(x) if x else None


# ---------------------------------------------------------------------------
# «Salute delle sorgenti» (#842): una riga per fonte, con quello che alimenta
# ---------------------------------------------------------------------------

#: ``unknown`` è una fonte che nessun processo ha ancora chiamato: non si
#: legge «ok», perché nessuno l'ha vista rispondere. ``stale``: l'ultima
#: chiamata è riuscita, ma più indietro di quanto la sua cadenza consenta.
SourceStatus = Literal["ok", "stale", "error", "unknown"]


class SourceCadence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    #: ``None``: la fonte non ha una cadenza fissa e non va mai «in ritardo».
    cadence_minutes: int | None = Field(gt=0)
    why: str = Field(min_length=1)


class CadenceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    grace_factor: float = Field(ge=1)
    sources: dict[str, SourceCadence]

    def stale_after(self, source: str) -> timedelta | None:
        c = self.sources.get(source)
        if c is None or c.cadence_minutes is None:
            return None
        return timedelta(minutes=c.cadence_minutes * self.grace_factor)


@cache
def cadence_config() -> CadenceConfig:
    text = resources.files("limen.config").joinpath("sources_cadence.yaml").read_text("utf-8")
    return CadenceConfig.model_validate(yaml.safe_load(text))


@dataclass(frozen=True, slots=True)
class Count:
    unmeasured: int
    total: int


@dataclass(frozen=True, slots=True)
class FeedImpact:
    hazard: HazardType
    component: str
    decides_measured: bool
    #: La fonte è in errore (o in ritardo) e senza di lei il pericolo può restare non
    #: misurato, e oggi ha davvero celle non misurate. È una causa
    #: *probabile*: il database dice quante celle, non per colpa di chi.
    likely_cause: bool
    #: I conteggi del pericolo, solo quando la fonte ne è una causa probabile;
    #: ``None`` altrimenti — non zero, che direbbe «nessuna per colpa sua».
    cells: Count | None
    municipalities: Count | None


@dataclass(frozen=True, slots=True)
class SourceHealth:
    id: str
    name: str
    static: bool
    status: SourceStatus
    last_ok: datetime | None
    last_error: datetime | None
    error: str | None
    http_status: int | None
    #: La cadenza attesa e dopo quanto la fonte è «in ritardo»; ``None`` se
    #: non ha una cadenza fissa.
    cadence_minutes: int | None
    stale_after_minutes: int | None
    feeds: list[FeedImpact]


@dataclass(frozen=True, slots=True)
class HazardCoverage:
    hazard: HazardType
    cells: Count
    #: ``None`` se il rollup per comune non si legge: ignoto, non zero.
    municipalities: Count | None
    likely_causes: list[str]


def source_status(
    row: RigaFonte | None,
    *,
    stale_after: timedelta | None = None,
    now: datetime | None = None,
) -> SourceStatus:
    """L'errore vince sul ritardo: l'ultima chiamata fallita dice di più."""
    if row is None or (row.ultimo_ok is None and row.ultimo_errore is None):
        return "unknown"
    if in_errore(row.ultimo_ok, row.ultimo_errore):
        return "error"
    if (
        stale_after is not None
        and now is not None
        and row.ultimo_ok is not None
        and now - row.ultimo_ok > stale_after
    ):
        return "stale"
    return "ok"


def sources_report(
    rows: Iterable[RigaFonte],
    cells: Mapping[str, Misurate],
    municipalities: Mapping[str, Misurate],
    *,
    now: datetime,
    cadences: CadenceConfig | None = None,
) -> tuple[list[SourceHealth], list[HazardCoverage]]:
    """Ogni fonte conosciuta, anche mai chiamata, e la copertura per pericolo.

    I conteggi vengono da ``latest_risk.measured`` e da ``mv_comune_risk``:
    nessuna stima. Un pericolo senza valutazioni non compare fra le coperture.
    Una fonte senza voce in ``sources_cadence.yaml`` non va mai «in ritardo».
    """
    cfg = cadences or cadence_config()
    by_id = {r.fonte: r for r in rows}

    def count(m: Mapping[str, Misurate], h: HazardType) -> Count | None:
        x = m.get(h.value)
        return Count(x.non_misurate, x.totali) if x is not None else None

    sources: list[SourceHealth] = []
    causes: dict[HazardType, list[str]] = {}
    for fonte in FONTI.values():
        row = by_id.get(fonte.id)
        stale_after = cfg.stale_after(fonte.id)
        status = source_status(row, stale_after=stale_after, now=now)
        cadence = cfg.sources.get(fonte.id)
        feeds: list[FeedImpact] = []
        for a in fonte.feeds:
            c = count(cells, a.hazard)
            likely = (
                status in ("error", "stale")
                and a.decides_measured
                and not fonte.statica
                and c is not None
                and c.unmeasured > 0
            )
            if likely and fonte.id not in causes.setdefault(a.hazard, []):
                causes[a.hazard].append(fonte.id)
            feeds.append(
                FeedImpact(
                    hazard=a.hazard,
                    component=a.component,
                    decides_measured=a.decides_measured,
                    likely_cause=likely,
                    cells=c if likely else None,
                    municipalities=count(municipalities, a.hazard) if likely else None,
                )
            )
        sources.append(
            SourceHealth(
                id=fonte.id,
                name=fonte.nome,
                static=fonte.statica,
                status=status,
                last_ok=row.ultimo_ok if row else None,
                last_error=row.ultimo_errore if row else None,
                error=row.errore if row else None,
                http_status=row.stato_http if row else None,
                cadence_minutes=cadence.cadence_minutes if cadence else None,
                stale_after_minutes=(
                    round(stale_after.total_seconds() / 60) if stale_after else None
                ),
                feeds=feeds,
            )
        )
    coverage = [
        HazardCoverage(
            hazard=HazardType(h),
            cells=Count(m.non_misurate, m.totali),
            municipalities=count(municipalities, HazardType(h)),
            likely_causes=causes.get(HazardType(h), []),
        )
        for h, m in sorted(cells.items())
        if h in {x.value for x in HazardType}
    ]
    return sources, coverage


# ---------------------------------------------------------------------------
# Completezza per consumatore: l'ultimo canary meteo del notturno (#862)
# ---------------------------------------------------------------------------

#: ``unknown``: il canary non ha registrato l'esito della sonda (saltato,
#: scaduto, fallito prima delle sonde). Mai «ok» per difetto.
ConsumerStatus = Literal["ok", "failing", "unknown"]


@dataclass(frozen=True, slots=True)
class ConsumerCheck:
    probe: str
    consumer: str
    required: bool
    status: ConsumerStatus


@dataclass(frozen=True, slots=True)
class WeatherConsumers:
    checked_at: datetime | None
    #: Lo stato della riga di ``job_runs``; ``warn`` quando è ``ok`` con l'avviso.
    status: str
    consumers: list[ConsumerCheck]


def weather_consumers(run: JobRun | None) -> WeatherConsumers | None:
    """Ogni consumatore del meteo e se l'ultimo canary gli ha dato dati.

    Legge le metriche del compito ``canary`` del lotto meteo: solo i nomi
    delle sonde fallite, non i conteggi delle serie. ``None`` se il canary
    non ha mai girato.
    """
    if run is None:
        return None
    failing = run.metrics.get("failing")
    known = run.status == "ok" and isinstance(failing, list)
    falliti = set(map(str, failing)) if isinstance(failing, list) else set()
    # I nomi e i consumatori non dipendono né dal giorno né dal modello.
    probes = weather_canary.build_probes(run.started_at, None)
    status = "warn" if run.status == "ok" and run.metrics.get("avviso") else run.status
    return WeatherConsumers(
        checked_at=run.finished_at,
        status=status,
        consumers=[
            ConsumerCheck(
                probe=p.name,
                consumer=p.consumer,
                required=p.required,
                status=("failing" if p.name in falliti else "ok") if known else "unknown",
            )
            for p in probes
        ],
    )
