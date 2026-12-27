"""Dove va a finire la richiesta meteo (#142).

L'API pubblica ha un tetto di 10.000 chiamate al giorno e lo sweep ne chiede
circa diecimila località a tick: esaurirlo ha spento alluvione e incendio su
tutta l'Italia. Open-Meteo è open source e si ospita, e questi test fissano
le regole della sostituzione: vuota non cambia niente, valorizzata vale per
le previsioni, e portata e onde hanno i loro URL (#858), perché l'istanza le
serve dal bucket ma è un'altra rotta.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from importlib import import_module
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import Response

from limen.api.endpoints import risk as risk_endpoints
from limen.config.settings import get_settings
from limen.integrations.openmeteo import client as meteo_client
from limen.integrations.openmeteo import flood as meteo_flood
from limen.integrations.openmeteo.dtos import ModelRain
from limen.integrations.openmeteo.previous_runs import SPREAD_MODELS


@pytest.fixture(autouse=True)
def _settings_pulite(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Il profilo (#862) vince sugli URL singoli che questi test impostano.
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_senza_configurazione_si_parla_con_l_api_pubblica(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Esplicito a vuoto, non «non impostato»: `Settings` legge anche il `.env`
    # del repo, e su una macchina che ospita davvero l'istanza quel file le
    # variabili ce le ha. Un test che passa o fallisce secondo la macchina non
    # sta misurando il codice.
    for chiave in (
        "OPENMETEO__FORECAST_URL",
        "OPENMETEO__ARCHIVE_URL",
        "OPENMETEO__FLOOD_URL",
        "OPENMETEO__MARINE_URL",
        "OPENMETEO__MODELS",
    ):
        monkeypatch.setenv(chiave, "")
    get_settings.cache_clear()

    assert meteo_client.forecast_url() == meteo_client.FORECAST_URL
    assert meteo_client.archive_url() == meteo_client.ARCHIVE_URL
    assert meteo_client.weather_model() is None
    assert meteo_flood.flood_url() == meteo_flood.FLOOD_URL
    assert meteo_flood.marine_url() == meteo_flood.MARINE_URL


def test_l_istanza_propria_sostituisce_portata_e_onde(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#858: l'istanza serve GloFAS e onde dal bucket; l'API pubblica ne pagava la quota."""
    monkeypatch.setenv("OPENMETEO__FLOOD_URL", "http://openmeteo:8080/v1/flood")
    monkeypatch.setenv("OPENMETEO__MARINE_URL", "http://openmeteo:8080/v1/marine")
    get_settings.cache_clear()

    assert meteo_flood.flood_url() == "http://openmeteo:8080/v1/flood"
    assert meteo_flood.marine_url() == "http://openmeteo:8080/v1/marine"


async def test_scalari_del_centroide_vanno_agli_url_configurati(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENMETEO__FLOOD_URL", "http://openmeteo:8080/v1/flood")
    monkeypatch.setenv("OPENMETEO__MARINE_URL", "http://openmeteo:8080/v1/marine")
    get_settings.cache_clear()
    chiesti: list[str] = []

    class _Vuota:
        async def get_json(self, _key: str) -> object:
            return None

        async def set_json(self, _key: str, _value: object, *, ttl_seconds: int) -> None:
            return None

    async def _fetch(_method: str, url: str, **_kw: object) -> httpx.Response:
        chiesti.append(url)
        return httpx.Response(200, json={}, request=httpx.Request("GET", url))

    monkeypatch.setattr(meteo_client, "fetch_with_retry", _fetch)
    client = meteo_flood.OpenMeteoFloodClient(cache=_Vuota())
    await client._fluvial(16.0, 41.0)
    await client._coastal(16.0, 41.0)

    assert chiesti == ["http://openmeteo:8080/v1/flood", "http://openmeteo:8080/v1/marine"]


async def test_con_l_istanza_propria_la_pausa_pubblica_non_ferma_glofas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La pausa dopo un 429 è della quota pubblica: l'istanza propria non ne ha."""
    monkeypatch.setattr(meteo_flood, "_pausa_fino", datetime.now(UTC) + timedelta(hours=3))
    chiesti: list[str] = []

    async def _fetch(_method: str, url: str, **_kw: object) -> httpx.Response:
        chiesti.append(url)
        return httpx.Response(200, json={}, request=httpx.Request("GET", url))

    monkeypatch.setattr(meteo_client, "fetch_with_retry", _fetch)
    client = meteo_flood.OpenMeteoFloodClient()
    assert await client._get(meteo_flood.FLOOD_URL, {}, "openmeteo.flood.fluvial") is None
    await client._get("http://openmeteo:8080/v1/flood", {}, "openmeteo.flood.fluvial")

    assert chiesti == ["http://openmeteo:8080/v1/flood"]


def test_l_istanza_propria_sostituisce_previsione_e_archivio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    monkeypatch.setenv("OPENMETEO__ARCHIVE_URL", "http://openmeteo:8080/v1/archive")
    monkeypatch.setenv("OPENMETEO__MODELS", "ecmwf_ifs025")
    get_settings.cache_clear()

    assert meteo_client.forecast_url() == "http://openmeteo:8080/v1/forecast"
    assert meteo_client.archive_url() == "http://openmeteo:8080/v1/archive"
    assert meteo_client.weather_model() == "ecmwf_ifs025"


def test_la_griglia_pluviale_segue_la_previsione(monkeypatch: pytest.MonkeyPatch) -> None:
    """È il consumo più grosso che resta, e passa dallo stesso endpoint."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()

    from limen.integrations.openmeteo.client import forecast_url

    assert forecast_url() == "http://openmeteo:8080/v1/forecast"
    # Portata e onde hanno i loro URL: la previsione non li trascina con sé.
    monkeypatch.setenv("OPENMETEO__FLOOD_URL", "")
    monkeypatch.setenv("OPENMETEO__MARINE_URL", "")
    get_settings.cache_clear()
    assert meteo_flood.flood_url().startswith("https://flood-api.open-meteo.com")
    assert meteo_flood.marine_url().startswith("https://marine-api.open-meteo.com")


def test_il_modello_si_nomina_solo_sulle_previsioni(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__MODELS", "ecmwf_ifs025")
    get_settings.cache_clear()

    originali = {"hourly": "precipitation"}
    params = meteo_flood._with_model(originali)
    assert params["models"] == "ecmwf_ifs025"
    # Non muta l'originale: la stessa forma serve anche alle chiamate su
    # GloFAS, che un `models` del modello meteo lo rifiuterebbero.
    assert originali == {"hourly": "precipitation"}


def test_senza_modello_i_parametri_restano_quelli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__MODELS", "")
    get_settings.cache_clear()

    originali = {"hourly": "precipitation"}
    assert meteo_flood._with_model(originali) == originali


def _ore(adesso: datetime, valori: list[float]) -> dict[str, object]:
    """Una risposta oraria che parte due ore prima di `adesso`."""
    inizio = adesso.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
    return {
        "hourly": {
            "time": [
                (inizio + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(len(valori))
            ],
            "precipitation": valori,
        }
    }


async def test_la_pioggia_del_riquadro_passa_dall_istanza_propria(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#159: il riquadro della cella chiedeva all'API pubblica dal browser."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()
    adesso = datetime.now(UTC)
    # Due ore passate (fuori dalla finestra), poi 48 ore di pioggia, poi altre
    # ore oltre le 48 che non vanno contate.
    valori = [9.0, 9.0] + [1.0] * 47 + [4.0] + [9.0] * 20
    chieste: list[str] = []

    def risponde(req: httpx.Request) -> httpx.Response:
        chieste.append(str(req.url))
        return httpx.Response(200, json=_ore(adesso, valori))

    async with httpx.AsyncClient(transport=httpx.MockTransport(risponde)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_outlook(
            lon=13.9, lat=42.3
        )

    assert chieste and chieste[0].startswith("http://openmeteo:8080/v1/forecast")
    assert esito is not None
    assert esito["peak_mmh"] == 4.0
    # Le ore già passate e quelle oltre le 48 restano fuori: 47 ore a 1 mm e una a 4.
    assert esito["total_mm"] == 51.0


async def test_senza_dati_il_riquadro_dice_non_lo_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nessun campione non è «niente pioggia»: è `None`."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()

    def vuota(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"hourly": {"time": [], "precipitation": []}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(vuota)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_outlook(
            lon=13.9, lat=42.3
        )
    assert esito is None


async def test_la_forbice_dei_modelli_chiede_tutti_i_modelli_in_una_volta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un modello senza dati sul punto non vale zero: dice perché manca (#859)."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()
    chieste: list[httpx.URL] = []

    def risponde(req: httpx.Request) -> httpx.Response:
        chieste.append(req.url)
        return httpx.Response(
            200,
            json={
                "hourly": {
                    "precipitation_a": [1.0] * 72,
                    "precipitation_b": [0.5] * 72,
                    "precipitation_c": [None] * 72,
                    "precipitation_d": [0.0] * 5 + [None] * 67,
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(risponde)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_by_model(
            lon=13.78, lat=45.65, models=("a", "b", "c", "d", "e")
        )

    assert len(chieste) == 1
    assert chieste[0].params["models"] == "a,b,c,d,e"
    assert esito is not None
    assert [(m.model, m.mm, m.reason, m.valid_hours) for m in esito] == [
        ("a", 72.0, None, 72),
        ("b", 36.0, None, 72),
        ("c", None, "empty", 0),
        ("d", None, "gappy", 5),
        ("e", None, "empty", 0),
    ]


async def test_la_forbice_con_la_serie_vuota_dice_vuoto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()

    def vuota(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"hourly": {}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(vuota)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_by_model(
            lon=13.78, lat=45.65, models=("a",)
        )
    assert esito is not None
    assert [(m.mm, m.reason) for m in esito] == [(None, "empty")]


async def test_la_forbice_senza_risposta_e_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    get_settings.cache_clear()

    def giu(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"reason": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(giu)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_by_model(
            lon=13.78, lat=45.65, models=("a",)
        )
    assert esito is None


class _Conn:
    async def fetchrow(self, *_: object) -> dict[str, float]:
        return {"lon": 15.8, "lat": 40.64}


@asynccontextmanager
async def _acquire() -> AsyncIterator[_Conn]:
    yield _Conn()


class _Health:
    """Le corse ferme decise dal test, senza leggere il bucket."""

    def __init__(self, stalled: frozenset[str] = frozenset()) -> None:
        self.stalled = stalled

    async def stalled_models(self, models: Any, now: datetime) -> frozenset[str]:
        return self.stalled & frozenset(models)


_TRE = [
    ModelRain(model="ecmwf_ifs025", mm=12.34, valid_hours=72),
    ModelRain(model="dwd_icon_eu", mm=None, valid_hours=0, reason="empty"),
    ModelRain(model="gfs_seamless", mm=3.0, valid_hours=72),
]


@pytest.mark.parametrize(
    ("risposta", "attese"),
    [
        (
            _TRE,
            [
                ("ecmwf_ifs025", True, None),
                ("dwd_icon_eu", False, "empty"),
                ("gfs_seamless", True, None),
            ],
        ),
        (None, [(m, False, "no_response") for m in SPREAD_MODELS]),
    ],
)
async def test_rain_models_dice_quale_modello_manca_e_perche(
    monkeypatch: pytest.MonkeyPatch,
    risposta: list[ModelRain] | None,
    attese: list[tuple[str, bool, str | None]],
) -> None:
    """Il modello che manca resta nella risposta, col motivo (#859)."""
    monkeypatch.setattr(risk_endpoints, "acquire", _acquire)
    meteo = SimpleNamespace(get_rain_by_model=AsyncMock(return_value=risposta))
    response = Response()
    deps: Any = SimpleNamespace(openmeteo=meteo, weather_health=_Health())

    corpo = await risk_endpoints.cell_rain_models("it-basilicata|1|1", response, deps)

    assert meteo.get_rain_by_model.call_args.kwargs["models"] == SPREAD_MODELS
    assert [(r["id"], r["available"], r["reason"]) for r in corpo["requested"]] == attese
    presenti = risposta is not None
    assert [m["id"] for m in corpo["modelli"]] == (
        ["gfs_seamless", "ecmwf_ifs025"] if presenti else []
    )
    assert response.headers["Cache-Control"] == ("public, max-age=1800" if presenti else "no-store")


async def test_la_forbice_toglie_i_modelli_dalla_corsa_ferma(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Un modello fermo con tutte le ore esce dalla forbice e lo si dice (#859)."""
    monkeypatch.setattr(risk_endpoints, "acquire", _acquire)
    meteo = SimpleNamespace(get_rain_by_model=AsyncMock(return_value=_TRE))
    response = Response()
    deps: Any = SimpleNamespace(
        openmeteo=meteo, weather_health=_Health(frozenset({"gfs_seamless"}))
    )

    corpo = await risk_endpoints.cell_rain_models("it-basilicata|1|1", response, deps)

    assert [m["id"] for m in corpo["modelli"]] == ["ecmwf_ifs025"]
    gfs = next(r for r in corpo["requested"] if r["id"] == "gfs_seamless")
    assert gfs == {
        "id": "gfs_seamless",
        "nome": "GFS (NOAA, USA)",
        "available": False,
        "reason": "stalled",
        "valid_hours": 72,
    }


@pytest.mark.parametrize(
    ("istanza", "atteso"),
    [("http://istanza.invalid:8080", "istanza.invalid"), ("http://127.0.0.1:8085", None)],
)
async def test_l_istanza_senza_indirizzo_si_dice_per_nome(
    monkeypatch: pytest.MonkeyPatch, istanza: str, atteso: str | None
) -> None:
    monkeypatch.setenv("OPENMETEO__PROFILE", "autonomous")
    monkeypatch.setenv("OPENMETEO__INSTANCE_URL", istanza)
    get_settings.cache_clear()
    assert await meteo_client.istanza_senza_indirizzo() == atteso


async def test_l_api_pubblica_non_si_cerca(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__PROFILE", "public")
    get_settings.cache_clear()
    assert await meteo_client.istanza_senza_indirizzo() is None


async def test_ogni_indirizzo_dell_istanza_conta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__FLOOD_URL", "http://portata.invalid:8080/v1/flood")
    get_settings.cache_clear()
    assert await meteo_client.istanza_senza_indirizzo() == "portata.invalid"


@pytest.mark.parametrize("comando", ["forecast_history", "monitor_once"])
async def test_a_mano_senza_indirizzo_non_si_tocca_il_database(
    monkeypatch: pytest.MonkeyPatch, comando: str
) -> None:
    cli = import_module(f"limen.cli.{comando}")
    monkeypatch.setattr(cli, "istanza_senza_indirizzo", AsyncMock(return_value="openmeteo"))
    pool = AsyncMock()
    monkeypatch.setattr(cli, "lifespan_pool", pool)
    assert await cli.run() == 1
    pool.assert_not_called()


async def test_gli_strumenti_mcp_senza_indirizzo_rifiutano(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.agents.workflows import forecast_history, main_workflow
    from limen.mcp import tools

    calcola = AsyncMock()
    monkeypatch.setattr(tools, "check_admin_token", lambda _: None)
    monkeypatch.setattr(forecast_history, "run_forecast_history", calcola)
    monkeypatch.setattr(main_workflow, "build_hazard_workflow", calcola)
    monkeypatch.setattr(meteo_client, "istanza_senza_indirizzo", AsyncMock(return_value="x"))
    assert "error" in await tools.run_forecast_history()
    assert "error" in await tools.run_monitor("it-puglia")
    calcola.assert_not_called()
