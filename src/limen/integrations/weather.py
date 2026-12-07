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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal, Protocol

from limen.config.settings import get_settings
from limen.integrations.openmeteo.client import weather_model

if TYPE_CHECKING:
    from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample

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


class WeatherSource(Protocol):
    """Le quattro letture meteo che i consumatori usano oggi."""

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

    def __init__(self, client: _OpenMeteoReads) -> None:
        self._client = client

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
