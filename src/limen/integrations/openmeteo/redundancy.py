"""La ridondanza dei modelli meteo, sopra Open-Meteo (#859).

Il 30/11/2026 il bucket di Open-Meteo ha smesso di pubblicare i domini DWD, e
l'istanza propria serve solo ciò che sincronizza dal bucket: un modello si può
fermare senza che l'istanza dia un errore (un 200 tutto ``null``). Qui le due
domande con cui lo sweep sceglie il modello di un tick:

- la corsa del modello è ferma? :class:`BucketRunHealth` legge il
  ``static/meta.json`` del bucket, con la stessa regola della pagina «Meteo»
  (:func:`limen.core.weather_intelligence.run_stalled`), e solo quando la
  previsione va all'istanza propria: l'API pubblica serve ancora i modelli che
  il bucket non aggiorna;
- la serie letta serve? :func:`window_problem` dice ``empty`` quando non ha
  un'ora di pioggia, ``stale_data`` quando finisce prima della valutazione.

Nessun fornitore nuovo (ADR 0001): si cambia modello, non endpoint, e mai
verso l'API pubblica.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from limen.config.settings import get_settings
from limen.core import weather_intelligence as rules
from limen.core.logging import get_logger
from limen.integrations._http import SharedHttpClient
from limen.integrations.openmeteo.client import weather_model
from limen.integrations.openmeteo.dtos import ModelRain, WeatherSample
from limen.integrations.openmeteo.profile import on_instance
from limen.integrations.openmeteo.weather_status import CACHE_TTL_SECONDS, fetch_run_meta

log = get_logger(__name__)

#: Perché un modello della catena è stato saltato.
SkipReason = Literal["stalled_run", "empty", "stale_data"]


@dataclass(frozen=True, slots=True)
class SkippedModel:
    """Un modello della catena saltato in un tick, e perché."""

    model: str
    reason: SkipReason

    def as_dict(self) -> dict[str, str]:
        return {"model": self.model, "reason": self.reason}


class RunHealth(Protocol):
    """Quali modelli hanno la corsa ferma, adesso."""

    async def stalled_models(self, models: Iterable[str], now: datetime) -> frozenset[str]: ...


class BucketRunHealth:
    """Le corse ferme secondo il ``static/meta.json`` del bucket.

    Un metadato illeggibile non dice «fermo»: resta il controllo sulla serie.
    I metadati stanno in memoria per :data:`CACHE_TTL_SECONDS`, come il
    rapporto della pagina «Meteo»: le corse escono ogni 3-6 ore e uno sweep
    orario non deve rileggerli per ogni AOI.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = CACHE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._metas: dict[str, tuple[float, rules.RunMeta | None]] = {}

    async def _meta(self, domain: str) -> rules.RunMeta | None:
        hit = self._metas.get(domain)
        if hit is not None and self._clock() - hit[0] < self._ttl:
            return hit[1]
        meta = await fetch_run_meta(domain, await SharedHttpClient.get())
        self._metas[domain] = (self._clock(), meta)
        return meta

    async def stalled_models(self, models: Iterable[str], now: datetime) -> frozenset[str]:
        if not on_instance("forecast"):
            return frozenset()
        out: set[str] = set()
        for model in dict.fromkeys(models):
            domain = rules.BUCKET_DOMAIN.get(model)
            if domain is None:
                continue
            meta = await self._meta(domain)
            if meta is not None and rules.run_stalled(meta, now):
                out.add(model)
        return frozenset(out)


#: Uno solo per processo: la cache dei metadati vale per tutti gli sweep.
_DEFAULT_HEALTH = BucketRunHealth()


def default_health() -> RunHealth:
    return _DEFAULT_HEALTH


def sweep_chain() -> list[str | None]:
    """I modelli che lo sweep prova, in ordine (#859).

    Il primo è ``OPENMETEO__MODELS`` (``None`` se non è nominato: l'API
    pubblica sceglie da sé), poi ``OPENMETEO__SWEEP_FALLBACK_MODELS`` senza il
    primario. Lo usano lo sweep e ``limen weather-check``: la catena provata
    dal canary è quella dello sweep.
    """
    primary = weather_model()
    return [primary, *(m for m in get_settings().openmeteo.sweep_fallback if m != primary)]


def window_problem(
    series: Iterable[Sequence[WeatherSample]], window_end: datetime
) -> SkipReason | None:
    """Che cosa non va nella pioggia letta per una finestra, o ``None``.

    ``empty``: nessuna ora con un valore, in nessuna serie. ``stale_data``:
    l'ultima ora con un valore viene prima dell'ora della valutazione, cioè
    i dati finiscono prima di adesso (la regola ``data_until <= now`` della
    pagina «Meteo»): il sincronizzatore non segue.
    """
    last: datetime | None = None
    for serie in series:
        for s in serie:
            if s.precipitation_mm is not None and (last is None or s.timestamp > last):
                last = s.timestamp
    if last is None:
        return "empty"
    if last < window_end.replace(minute=0, second=0, microsecond=0):
        return "stale_data"
    return None


async def exclude_stalled(
    rains: list[ModelRain] | None, health: RunHealth, now: datetime | None = None
) -> list[ModelRain] | None:
    """La forbice senza i modelli dalla corsa ferma (#859).

    Un modello fermo può avere ancora tutte le ore (una corsa IFS copre dieci
    giorni): contarlo allargherebbe la forbice con una previsione vecchia.
    Resta nella risposta con ``reason="stalled"`` e ``mm=None``, così la
    scheda dice che c'era e perché non conta.
    """
    if rains is None:
        return None
    stalled = await health.stalled_models([r.model for r in rains], now or datetime.now(UTC))
    if not stalled:
        return rains
    return [
        ModelRain(model=r.model, mm=None, valid_hours=r.valid_hours, reason="stalled")
        if r.model in stalled
        else r
        for r in rains
    ]
