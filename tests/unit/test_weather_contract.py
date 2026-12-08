"""Il contratto dei fornitori meteo, provato con il suo kit (#854).

Tre fornitori davanti allo stesso kit:

- Open-Meteo, l'unico vero, sul suo filo finto: passa, con una sola lacuna
  nota e scritta qui sotto;
- un fornitore di riferimento in memoria, conforme per costruzione: prova che
  il kit non chiede più del contratto;
- un fornitore rotto apposta: prova che il kit vede ogni regola infranta.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

import httpx
import pytest

from limen.config.settings import get_settings
from limen.core.logging import get_logger
from limen.integrations.openmeteo.client import OpenMeteoHttpClient
from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample
from limen.integrations.weather import (
    Endpoint,
    OpenMeteoWeatherSource,
    WeatherProvenance,
    WeatherSource,
)
from limen.integrations.weather_contract import (
    CONTRACT_VERSION,
    UNITS,
    ContractViolation,
    check_provenance,
    check_sample,
)

from .weather_contract import ALL_MISSING, CANONICAL, Truth, codes, run_contract

log = get_logger(__name__)

#: Le lacune di Open-Meteo che il kit trova oggi. `get_api` somma i giorni
#: noti e restituisce 0,0 quando non ne conosce nessuno: per API_30 una serie
#: tutta mancante vale «asciutto». Correggerla sposta il punteggio frana nei
#: casi degradati, quindi non si fa in questa PR (#850). Quando si corregge,
#: questo insieme si svuota e il test lo pretende.
OPEN_METEO_KNOWN_GAPS = {("missing_as_zero", "all_missing.antecedent_rain")}


@pytest.fixture(autouse=True)
def _public_profile(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for key in (
        "OPENMETEO__PROFILE",
        "OPENMETEO__FORECAST_URL",
        "OPENMETEO__ARCHIVE_URL",
        "OPENMETEO__MODELS",
    ):
        monkeypatch.setenv(key, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# --- Open-Meteo sul suo filo ------------------------------------------------


def _hourly(truth: Truth) -> dict[str, Any]:
    """La verità nel formato di Open-Meteo: ora di fine, UTC senza fuso, km/h."""
    hours = truth.hours
    return {
        "hourly": {
            "time": [h.end.strftime("%Y-%m-%dT%H:%M") for h in hours],
            "precipitation": [h.precipitation_mm for h in hours],
            "temperature_2m": [h.temperature_c for h in hours],
            "relative_humidity_2m": [h.relative_humidity_pct for h in hours],
            "wind_speed_10m": [h.wind_speed_kmh for h in hours],
        }
    }


class _OpenMeteoHarness:
    def _source(self, transport: httpx.AsyncBaseTransport) -> WeatherSource:
        http = httpx.AsyncClient(transport=transport)
        return OpenMeteoWeatherSource(OpenMeteoHttpClient(http_client=http))

    def healthy(self, truth: Truth) -> WeatherSource:
        def handler(request: httpx.Request) -> httpx.Response:
            params = request.url.params
            assert params["timezone"] == "UTC"
            if "daily" in params:
                return httpx.Response(
                    200, json={"daily": {"precipitation_sum": list(truth.daily_rain_mm)}}
                )
            nodes = params["latitude"].split(",")
            if len(nodes) == 1:
                return httpx.Response(200, json=_hourly(truth))
            return httpx.Response(200, json=[_hourly(truth) for _ in nodes])

        return self._source(httpx.MockTransport(handler))

    def down(self) -> WeatherSource:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("istanza giù", request=request)

        return self._source(httpx.MockTransport(handler))


@pytest.mark.asyncio
async def test_open_meteo_passes_the_contract_but_for_its_known_gap() -> None:
    violations = await run_contract(_OpenMeteoHarness())
    found = {(v.code, v.detail.split(":")[0]) for v in violations}
    assert found == OPEN_METEO_KNOWN_GAPS, [v.detail for v in violations]


# --- Un fornitore di riferimento e uno rotto --------------------------------


def _samples(truth: Truth) -> list[WeatherSample]:
    return [
        WeatherSample(
            timestamp=h.end,
            precipitation_mm=h.precipitation_mm,
            temperature_c=h.temperature_c,
            relative_humidity_pct=h.relative_humidity_pct,
            wind_speed_kmh=h.wind_speed_kmh,
        )
        for h in truth.hours
    ]


class _ReferenceSource:
    """Conforme per costruzione: restituisce la verità, degrada come si deve."""

    def __init__(self, truth: Truth | None) -> None:
        self.truth = truth

    def provenance(self, *, endpoint: Endpoint, model: str | None = None) -> WeatherProvenance:
        return WeatherProvenance("reference", endpoint, model or "truth", self_hosted=True)

    def _degraded(self, label: str) -> None:
        log.warning("integration.degraded", label=label)

    def series(self, *, archive: bool = False) -> list[WeatherSample]:
        assert self.truth is not None
        return _samples(self.truth)

    async def centroid_snapshot(
        self,
        *,
        aoi_id: str,
        bbox: tuple[float, float, float, float],
        window_start: datetime,
        window_end: datetime,
    ) -> MeteoSnapshot | None:
        if self.truth is None:
            self._degraded("reference.snapshot")
            return None
        return MeteoSnapshot(
            centroid_lon=16.0,
            centroid_lat=40.0,
            window_start=window_start,
            window_end=window_end,
            samples=self.series(),
        )

    async def antecedent_rain(
        self, *, aoi_id: str, bbox: tuple[float, float, float, float], as_of: date, days: int
    ) -> float | None:
        if self.truth is None:
            self._degraded("reference.api")
            return None
        return self.truth.antecedent_mm

    async def rain_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        if self.truth is None:
            self._degraded("reference.rain_grid")
            return [[] for _ in nodes]
        return [self.series(archive=archive) for _ in nodes]

    async def fire_weather_grid(
        self,
        *,
        nodes: list[tuple[float, float]],
        window_start: datetime,
        window_end: datetime,
        archive: bool = False,
    ) -> list[list[WeatherSample]]:
        if self.truth is None:
            self._degraded("reference.fire_grid")
            return [[] for _ in nodes]
        return [self.series(archive=archive) for _ in nodes]


class _BrokenSource(_ReferenceSource):
    """Ogni lettura rompe una regola diversa, perché il kit le veda tutte."""

    def provenance(self, *, endpoint: Endpoint, model: str | None = None) -> WeatherProvenance:
        return WeatherProvenance("", endpoint, "", self_hosted=False)

    async def centroid_snapshot(self, **kw: Any) -> MeteoSnapshot | None:
        if self.truth is None:
            raise httpx.ConnectError("solleva invece di degradare")
        snap = await super().centroid_snapshot(**kw)
        assert snap is not None
        # Ora d'inizio invece che di fine.
        return snap.model_copy(
            update={
                "samples": [
                    s.model_copy(update={"timestamp": s.timestamp - timedelta(hours=1)})
                    for s in snap.samples
                ]
            }
        )

    async def antecedent_rain(self, **kw: Any) -> float | None:
        if self.truth is None:
            return 0.0
        return sum(v or 0.0 for v in self.truth.daily_rain_mm)

    async def rain_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        if self.truth is None:
            return []
        series = self.series()
        if kw.get("archive"):
            stamped = [
                s.model_copy(update={"timestamp": s.timestamp.replace(tzinfo=None)}) for s in series
            ]
            return [stamped for _ in kw["nodes"]]
        zeros = [
            s.model_copy(update={"precipitation_mm": s.precipitation_mm or 0.0}) for s in series
        ]
        return [zeros for _ in kw["nodes"]]

    async def fire_weather_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        if self.truth is None:
            return [[] for _ in kw["nodes"]]
        kelvin_ms = [
            s.model_copy(
                update={
                    "temperature_c": None if s.temperature_c is None else s.temperature_c + 273.15,
                    "wind_speed_kmh": None if s.wind_speed_kmh is None else s.wind_speed_kmh / 3.6,
                }
            )
            for s in self.series()
        ]
        return [kelvin_ms for _ in kw["nodes"]]


class _Harness:
    def __init__(self, cls: type[_ReferenceSource]) -> None:
        self.cls = cls

    def healthy(self, truth: Truth) -> WeatherSource:
        return self.cls(truth)

    def down(self) -> WeatherSource:
        return self.cls(None)


@pytest.mark.asyncio
async def test_the_reference_source_is_conformant() -> None:
    assert await run_contract(_Harness(_ReferenceSource)) == []


@pytest.mark.asyncio
async def test_the_kit_catches_every_broken_rule() -> None:
    violations = await run_contract(_Harness(_BrokenSource))
    assert codes(violations) == {
        "provenance",
        "time_convention",
        "timezone",
        "missing_as_zero",
        "units",
        "raised_on_read",
        "not_neutral",
        "no_degraded_log",
    }
    details = [(v.code, v.detail) for v in violations]
    assert any(
        c == "time_convention"
        and d.startswith("canonical.centroid_snapshot")
        and "etichettate all'inizio dell'ora" in d
        for c, d in details
    )
    assert [d for c, d in details if c == "raised_on_read"] == [
        "down.centroid_snapshot: ConnectError: solleva invece di degradare"
    ]
    assert any(c == "missing_as_zero" and d.startswith("canonical.rain_grid") for c, d in details)
    assert any(c == "units" and "temperature_c" in d for c, d in details)
    assert any(c == "units" and "wind_speed_kmh" in d for c, d in details)


# --- I controlli puri del modulo ---------------------------------------------


def test_contract_constants() -> None:
    assert CONTRACT_VERSION == "1.0"
    assert UNITS == {
        "precipitation_mm": "mm/h",
        "temperature_c": "°C",
        "relative_humidity_pct": "%",
        "wind_speed_kmh": "km/h",
    }


def test_check_sample_flags_fractions_and_off_hour_stamps() -> None:
    sample = WeatherSample(
        timestamp=CANONICAL.hours[0].end + timedelta(minutes=30), relative_humidity_pct=0.8
    )
    assert check_sample(sample, where="x") == [
        ContractViolation(
            "time_convention", f"x: {sample.timestamp.isoformat()} non è un'ora piena"
        )
    ]
    fraction = WeatherSample(timestamp=CANONICAL.hours[0].end, relative_humidity_pct=180.0)
    assert [v.code for v in check_sample(fraction, where="x")] == ["units"]


def test_check_provenance_requires_the_record() -> None:
    assert [v.code for v in check_provenance({"provider": "x"}, endpoint="forecast")] == [
        "provenance"
    ]
    wrong = WeatherProvenance("open-meteo", "archive", "best_match", self_hosted=False)
    assert len(check_provenance(wrong, endpoint="forecast")) == 1


def test_all_missing_truth_has_no_antecedent() -> None:
    assert ALL_MISSING.antecedent_mm is None
    assert CANONICAL.antecedent_mm == 7.5
