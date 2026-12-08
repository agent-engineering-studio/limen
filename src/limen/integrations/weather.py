"""Le letture meteo dei consumatori, dietro un'interfaccia sola (#857, #850).

I consumatori (lo sweep, la catena FWI, la previsione per cella) chiedono
quattro cose: la serie oraria di un punto per l'AOI, la pioggia oraria su una
griglia di nodi, il tempo d'incendio su una griglia, la pioggia antecedente
(API_30). Le chiedono a :class:`WeatherSource`, non a un URL: chi fornisce il
dato è una scelta della configurazione, e la provenienza (fornitore, modello,
istanza propria o pubblica) viaggia con la lettura.

L'unica implementazione è Open-Meteo, l'istanza propria o l'API pubblica che
già serve tutto (ADR 0001, `docs/misure/earthkit-poc-853.md`): nessun
fornitore nuovo qui.

Un'ora che la fonte non ha resta ``None`` in ``precipitation_mm``: non è
un'ora asciutta (CLAUDE.md, «non misurato ≠ nessun pericolo»).

**Ridondanza (#859).** :meth:`WeatherSource.forecast_window` legge la finestra
dello sweep (centroide più griglia) con **un** modello: quello configurato o,
se la sua corsa è ferma o la serie vuota, il primo sano di
``OPENMETEO__SWEEP_FALLBACK_MODELS``. Mai due modelli nella stessa finestra;
tutti falliti ⇒ niente pioggia, cioè «non misurato», mai zero.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any, Literal, Protocol

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations.openmeteo.client import weather_model
from limen.integrations.openmeteo.redundancy import (
    RunHealth,
    SkippedModel,
    SkipReason,
    default_health,
    window_problem,
)

if TYPE_CHECKING:
    from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample

log = get_logger(__name__)

Endpoint = Literal["forecast", "archive"]

#: Il nome che Open-Meteo dà alla scelta automatica del modello, quando la
#: richiesta non ne nomina uno.
BEST_MATCH = "best_match"


@dataclass(frozen=True, slots=True)
class WeatherProvenance:
    """Da dove viene una lettura: per i log, le note del contesto, i report.

    ``model`` è il modello **chiesto**: con ``best_match`` Open-Meteo sceglie
    da sé e non dice quale ha usato. ``self_hosted`` dice se l'endpoint è
    l'istanza propria (URL configurato) o l'API pubblica. Niente URL: è un
    dettaglio del deployment, non della lettura.
    """

    provider: str
    endpoint: Endpoint
    model: str
    self_hosted: bool

    def as_dict(self) -> dict[str, str | bool]:
        return {
            "provider": self.provider,
            "endpoint": self.endpoint,
            "model": self.model,
            "self_hosted": self.self_hosted,
        }


@dataclass(frozen=True, slots=True)
class ForecastWindow:
    """La finestra meteo di un tick: centroide e griglia, dallo stesso modello.

    ``provenance`` va com'è in ``ctx.notes["meteo"]``: con un ripiego porta
    ``model`` (quello usato), ``primary`` e ``skipped`` (chi è stato saltato e
    perché); a catena esaurita ``model`` è ``None`` e ``measured`` è falso.
    """

    snapshot: MeteoSnapshot | None
    grid: list[list[WeatherSample]]
    provenance: dict[str, Any]
    skipped: tuple[SkippedModel, ...] = field(default=())


class WeatherSource(Protocol):
    """Le letture meteo che i consumatori usano oggi."""

    def provenance(self, *, endpoint: Endpoint, model: str | None = None) -> WeatherProvenance:
        """Chi risponde a una lettura su ``endpoint``, con ``model`` se imposto."""
        ...

    async def centroid_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
    ) -> MeteoSnapshot | None:
        """La serie oraria al centro dell'AOI; ``None`` se la fonte non risponde."""
        ...

    async def forecast_window(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
    ) -> ForecastWindow:
        """Centroide e griglia di pioggia della finestra, da un modello solo."""
        ...

    async def antecedent_rain(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> float | None:
        """La pioggia dei ``days`` giorni fino ad ``as_of`` (API_30); ``None`` se manca."""
        ...

    async def rain_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        """Una serie oraria per nodo, nello stesso ordine; vuota per un nodo senza risposta."""
        ...

    async def fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        """Temperatura, umidità, vento e pioggia orari per nodo (catena FWI)."""
        ...


class _OpenMeteoReads(Protocol):
    """La forma del client Open-Meteo (HTTP o in cache) che l'adattatore usa."""

    async def get_meteo_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
        model: str | None = None,
    ) -> MeteoSnapshot | None: ...

    async def get_api(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> dict[str, float]: ...

    async def get_rainfall_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        use_archive: bool = True,
        model: str | None = None,
    ) -> list[list[WeatherSample]]: ...

    async def get_fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        use_archive: bool = True,
    ) -> list[list[WeatherSample]]: ...


class OpenMeteoWeatherSource:
    """:class:`WeatherSource` su Open-Meteo (istanza propria o API pubblica).

    Avvolge il client esistente, in cache o no: retry, degrado neutro e tetti
    restano dove sono (`_http`, il client, la cache).
    """

    def __init__(self, client: _OpenMeteoReads, *, health: RunHealth | None = None) -> None:
        self._client = client
        self._health = health or default_health()

    def provenance(self, *, endpoint: Endpoint, model: str | None = None) -> WeatherProvenance:
        meteo = get_settings().openmeteo
        url = meteo.archive_url if endpoint == "archive" else meteo.forecast_url
        return WeatherProvenance(
            provider="open-meteo",
            endpoint=endpoint,
            model=model or weather_model() or BEST_MATCH,
            self_hosted=bool(url),
        )

    async def centroid_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
    ) -> MeteoSnapshot | None:
        return await self._client.get_meteo_snapshot(
            aoi_id=aoi_id, bbox=bbox, window_start=window_start, window_end=window_end
        )

    async def _read(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        model: str | None,
    ) -> tuple[MeteoSnapshot | None, list[list[WeatherSample]]]:
        # Il modello configurato non si nomina: le stesse chiamate e la stessa
        # chiave di cache di prima della #859, quindi lo stesso dato.
        extra: dict[str, str] = {} if model is None else {"model": model}
        snapshot = await self._client.get_meteo_snapshot(
            aoi_id=aoi_id, bbox=bbox, window_start=window_start, window_end=window_end, **extra
        )
        grid: list[list[WeatherSample]] = []
        if nodes:
            grid = await self._client.get_rainfall_grid(
                nodes=nodes,
                window_start=window_start,
                window_end=window_end,
                use_archive=False,
                **extra,
            )
        return snapshot, grid

    async def forecast_window(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
    ) -> ForecastWindow:
        primary = weather_model()
        fallbacks = [m for m in get_settings().openmeteo.sweep_fallback if m != primary]

        async def read(
            model: str | None,
        ) -> tuple[MeteoSnapshot | None, list[list[WeatherSample]]]:
            return await self._read(
                aoi_id=aoi_id,
                bbox=bbox,
                nodes=nodes,
                window_start=window_start,
                window_end=window_end,
                model=model,
            )

        if not fallbacks:
            snapshot, grid = await read(None)
            return ForecastWindow(
                snapshot, grid, dict(self.provenance(endpoint="forecast").as_dict())
            )

        chain: list[str | None] = [primary, *fallbacks]
        stalled = await self._health.stalled_models(
            [m for m in chain if m is not None], datetime.now(UTC)
        )
        skipped: list[SkippedModel] = []
        primary_name = primary or BEST_MATCH
        for i, model in enumerate(chain):
            name = model or BEST_MATCH
            reason: SkipReason | None = "stalled_run" if model in stalled else None
            snapshot, grid = None, []
            if reason is None:
                snapshot, grid = await read(None if i == 0 else model)
                reason = window_problem(
                    [*grid, snapshot.samples if snapshot is not None else []], window_end
                )
            if reason is None:
                prov: dict[str, Any] = dict(
                    self.provenance(endpoint="forecast", model=model).as_dict()
                )
                if skipped:
                    prov["primary"] = primary_name
                    prov["skipped"] = [s.as_dict() for s in skipped]
                return ForecastWindow(snapshot, grid, prov, tuple(skipped))
            skipped.append(SkippedModel(name, reason))
            log.warning(
                "integration.degraded",
                label="openmeteo.model_fallback",
                aoi_id=aoi_id,
                model=name,
                reason=reason,
                next_model=(chain[i + 1] or BEST_MATCH) if i + 1 < len(chain) else None,
            )

        log.warning(
            "integration.degraded",
            label="openmeteo.model_fallback",
            aoi_id=aoi_id,
            reason="chain_exhausted",
            skipped=[s.as_dict() for s in skipped],
        )
        prov = dict(self.provenance(endpoint="forecast").as_dict())
        prov.update(
            model=None,
            primary=primary_name,
            measured=False,
            skipped=[s.as_dict() for s in skipped],
        )
        return ForecastWindow(None, [[] for _ in nodes], prov, tuple(skipped))

    async def antecedent_rain(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        as_of: date,
        days: int,
    ) -> float | None:
        api = await self._client.get_api(aoi_id=aoi_id, bbox=bbox, as_of=as_of, days=days)
        return api.get(f"api_{days}d") if api else None

    async def rain_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        return await self._client.get_rainfall_grid(
            nodes=nodes, window_start=window_start, window_end=window_end, use_archive=archive
        )

    async def fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        return await self._client.get_fire_weather_grid(
            nodes=nodes, window_start=window_start, window_end=window_end, use_archive=archive
        )
