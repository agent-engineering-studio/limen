"""Un'ora ``null`` della fonte meteo resta non misurata, mai 0,0 mm (#857).

Due cose da dimostrare. Con dati completi niente cambia: il parser, il
bundle e il punteggio sono identici byte per byte a quelli del codice di
prima. Con ore mancanti la finestra d'innesco è «non misurata» o parziale,
mai asciutta: una finestra tutta mancante non chiude più il cancello.
"""

from __future__ import annotations

import json
import random
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from limen.agents.executors import shadow_challenger as shadow_mod
from limen.agents.executors.meteo_fetch import MeteoFetchExecutor
from limen.agents.executors.risk_scoring import RiskScoringExecutor
from limen.agents.workflows.forecast import challenger_scores
from limen.config.settings import get_settings
from limen.core.features import assembler
from limen.core.features.assembler import (
    assemble_bundles,
    rain_not_read,
    trigger_cumulata,
    trigger_window_hours,
)
from limen.core.models.context import MonitoringContext
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    ComponentBreakdown,
    RainfallSample,
    RainfallSeries,
    RiskScore,
    StaticFactors,
)
from limen.core.scoring.base import ScoringEngine
from limen.core.scoring.engine import MultiFactorScoringEngine
from limen.core.scoring.regional_thresholds import (
    CumulataBlock,
    load_hazard_thresholds,
    load_regional_thresholds,
)
from limen.data.repos.model_runs_repo import ModelRunRow
from limen.integrations.openmeteo import client as meteo_client
from limen.integrations.openmeteo.client import _parse_hourly
from limen.integrations.openmeteo.dtos import MeteoSnapshot, WeatherSample
from limen.integrations.weather import OpenMeteoWeatherSource

_VT = datetime(2026, 11, 20, 12, tzinfo=UTC)
_ORE = 48
_NODI = ((16.0, 40.0), (16.5, 40.0))
_CELLE = {"c-ovest": (16.0, 40.0), "c-est": (16.5, 40.0), "c-senza-rif": (16.1, 40.0)}


def _payload(valori: list[float | None]) -> dict[str, Any]:
    inizio = _VT - timedelta(hours=_ORE)
    return {
        "hourly": {
            "time": [
                (inizio + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(len(valori))
            ],
            "precipitation": valori,
            "soil_moisture_0_to_7cm": [0.3] * len(valori),
        }
    }


def _parse_prima(payload: dict[str, Any]) -> list[WeatherSample]:
    """Il parser prima di #857: l'unica differenza era ``or 0.0``."""
    return [
        s.model_copy(update={"precipitation_mm": s.precipitation_mm or 0.0})
        for s in _parse_hourly(payload)
    ]


def _to_series_prima(samples_in: Iterable[Any]) -> RainfallSeries:
    """``assembler._to_series`` prima di #857, copiato com'era."""
    samples: list[RainfallSample] = []
    for s in samples_in:
        ts = getattr(s, "timestamp", None)
        precip = getattr(s, "precipitation_mm", None)
        if ts is None or precip is None:
            continue
        samples.append(RainfallSample(timestamp=ts, precipitation_mm=float(precip)))
    return RainfallSeries(samples=tuple(samples))


@contextmanager
def _assembler_di_prima() -> Iterator[None]:
    originale = assembler._to_series
    assembler._to_series = _to_series_prima
    try:
        yield
    finally:
        assembler._to_series = originale


def _ctx(serie: list[list[WeatherSample]]) -> MonitoringContext:
    statici = {
        # Un versante predisposto: senza cancello supera il tetto di Basso.
        cid: StaticFactors(
            cell_id=cid,
            iffi_density_500=50.0,
            slope_deg=45.0,
            pai_class_norm=1.0,
            litho_weight=1.0,
            pioggia_riferimento_mm=None if cid == "c-senza-rif" else 40.0,
        )
        for cid in _CELLE
    }
    return MonitoringContext(
        aoi_id="it-basilicata",
        valuation_time=_VT,
        cell_ids=tuple(_CELLE),
        cell_centroids=_CELLE,
        static_by_cell=statici,
        rain_nodes=_NODI,
        rainfall_by_node=tuple(tuple(s) for s in serie),
        meteo_samples=tuple(serie[0]),
        api_30_mm=80.0,
        soil_moisture_0_7=0.3,
    )


def _punteggi(ctx: MonitoringContext) -> dict[str, str]:
    engine = MultiFactorScoringEngine()
    return {b.cell_id: engine.score(b).model_dump_json() for b in assemble_bundles(ctx)}


def _scenari() -> list[list[list[float | None]]]:
    rng = random.Random(857)
    asciutto = [[0.0] * (_ORE + 1) for _ in _NODI]
    temporale = [[0.0] * 30 + [12.0] * 6 + [0.0] * (_ORE + 1 - 36) for _ in _NODI]
    casuali = [
        [
            [round(rng.expovariate(1.0), 1) if rng.random() < 0.4 else 0.0 for _ in range(_ORE + 1)]
            for _ in _NODI
        ]
        for _ in range(20)
    ]
    return [asciutto, temporale, *casuali]


@pytest.fixture(autouse=True)
def _settings_puliti() -> Iterator[None]:
    """`Settings` legge anche `.env`: la cache non deve passare da un test all'altro."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize("scenario", _scenari())
def test_con_dati_completi_parser_bundle_e_punteggio_sono_identici(
    scenario: list[list[float | None]],
) -> None:
    payload = [_payload(valori) for valori in scenario]
    dopo = [_parse_hourly(p) for p in payload]
    prima = [_parse_prima(p) for p in payload]
    assert dopo == prima

    with _assembler_di_prima():
        bundle_prima = [b.model_dump_json() for b in assemble_bundles(_ctx(prima))]
        punteggi_prima = _punteggi(_ctx(prima))
    bundle_dopo = [b.model_dump_json() for b in assemble_bundles(_ctx(dopo))]
    assert bundle_dopo == bundle_prima
    assert _punteggi(_ctx(dopo)) == punteggi_prima


def test_il_parser_tiene_null_come_ora_non_misurata() -> None:
    campioni = _parse_hourly(_payload([1.0, None, 0.0]))
    assert [c.precipitation_mm for c in campioni] == [1.0, None, 0.0]


def test_l_assemblatore_passa_l_ora_non_misurata_al_bundle() -> None:
    serie = [_parse_hourly(_payload([1.0, None, 2.0])) for _ in _NODI]
    (bundle, *_) = assemble_bundles(_ctx(serie))
    pioggia = bundle.dynamic.rainfall
    assert [s.precipitation_mm for s in pioggia.samples] == [1.0, None, 2.0]
    assert pioggia.unmeasured_hours == 1


def test_una_finestra_tutta_mancante_non_chiude_il_cancello() -> None:
    """La coda oltre l'orizzonte del modello: prima diventava 24 ore asciutte."""
    valori: list[float | None] = [0.5] * (_ORE + 1 - 24) + [None] * 24
    payload = _payload(valori)
    dopo = _ctx([_parse_hourly(payload) for _ in _NODI])
    prima = _ctx([_parse_prima(payload) for _ in _NODI])
    engine = MultiFactorScoringEngine()
    tetto = load_regional_thresholds().cancello_innesco
    assert tetto is not None

    (b_dopo, *_) = assemble_bundles(dopo)
    (b_prima, *_) = assemble_bundles(prima)
    r_dopo, r_prima = engine.score(b_dopo), engine.score(b_prima)

    # Prima: 24 ore «asciutte», cumulata zero, cancello chiuso al tetto di Basso.
    assert r_prima.breakdown.meteo_terms.cumulata_norm == 0.0
    assert r_prima.score <= tetto.tetto
    # Dopo: la cumulata non è letta, il cancello resta aperto.
    assert r_dopo.breakdown.meteo_terms.cumulata_norm is None
    assert r_dopo.score > tetto.tetto


def test_un_nodo_senza_ore_misurate_ripiega_sulla_serie_dell_aoi() -> None:
    misurata = _parse_hourly(_payload([3.0] * (_ORE + 1)))
    vuota = _parse_hourly(_payload([None] * (_ORE + 1)))
    ctx = _ctx([vuota, misurata]).with_update(meteo_samples=tuple(misurata))
    per_cella = {b.cell_id: b.dynamic.rainfall for b in assemble_bundles(ctx)}
    assert per_cella["c-ovest"].measured
    assert per_cella["c-ovest"].total_mm == pytest.approx(3.0 * (_ORE + 1))


def test_la_pioggia_del_mezzogiorno_fwi_non_cambia_con_un_ora_mancante() -> None:
    giorno = _VT.date()
    campioni = [
        WeatherSample(
            timestamp=_VT - timedelta(hours=h),
            precipitation_mm=None if h == 3 else 1.0,
            temperature_c=25.0,
            relative_humidity_pct=40.0,
            wind_speed_kmh=10.0,
        )
        for h in range(30)
    ]
    snap = MeteoSnapshot(
        centroid_lon=16.0,
        centroid_lat=40.0,
        window_start=_VT - timedelta(hours=30),
        window_end=_VT,
        samples=campioni,
    )
    obs = snap.noon_observation(giorno, noon_hour=12)
    assert obs is not None
    # 24 ore nella finestra, una non misurata: la stessa somma di quando valeva 0.
    assert obs.rain_24h_mm == pytest.approx(23.0)
    assert snap.total_precipitation_mm == pytest.approx(29.0)


async def test_il_riquadro_dice_quante_ore_mancano(monkeypatch: pytest.MonkeyPatch) -> None:
    adesso = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    valori: list[float | None] = [1.0] * 24 + [None] * 30

    def risponde(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "hourly": {
                    "time": [
                        (adesso + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M")
                        for i in range(len(valori))
                    ],
                    "precipitation": valori,
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(risponde)) as http:
        esito = await meteo_client.OpenMeteoHttpClient(http_client=http).get_rain_outlook(
            lon=16.0, lat=40.0
        )
    assert esito == {"total_mm": 24.0, "peak_mmh": 1.0, "missing_hours": 24.0}


# ---------------------------------------------------------------------------
# L'interfaccia meteo e la provenienza
# ---------------------------------------------------------------------------
class _Client:
    def __init__(self) -> None:
        self.grid_calls: list[dict[str, Any]] = []

    async def get_meteo_snapshot(self, **_kw: Any) -> MeteoSnapshot | None:
        return None

    async def get_api(self, *, days: int, **_kw: Any) -> dict[str, float]:
        return {f"api_{days}d": 42.0}

    async def get_rainfall_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        self.grid_calls.append(kw)
        return [
            [WeatherSample(timestamp=kw["window_end"], precipitation_mm=1.0)] for _ in kw["nodes"]
        ]

    async def get_fire_weather_grid(self, **kw: Any) -> list[list[WeatherSample]]:
        self.grid_calls.append(kw)
        return [[] for _ in kw["nodes"]]


def test_provenienza_api_pubblica(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__PROFILE", "")
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    monkeypatch.setenv("OPENMETEO__MODELS", "")
    get_settings.cache_clear()
    fonte = OpenMeteoWeatherSource(_Client())
    assert fonte.provenance(endpoint="forecast").as_dict() == {
        "provider": "open-meteo",
        "endpoint": "forecast",
        "model": "best_match",
        "self_hosted": False,
    }
    assert fonte.provenance(endpoint="archive", model="cerra").model == "cerra"


def test_provenienza_istanza_propria(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "http://openmeteo:8080/v1/forecast")
    monkeypatch.setenv("OPENMETEO__MODELS", "italia_meteo_arpae_icon_2i")
    get_settings.cache_clear()
    try:
        p = OpenMeteoWeatherSource(_Client()).provenance(endpoint="forecast")
    finally:
        get_settings.cache_clear()
    assert p.self_hosted is True
    assert p.model == "italia_meteo_arpae_icon_2i"


def test_provenienza_con_il_profilo_autonomo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Il profilo manda le letture all'istanza anche senza URL singoli (#862)."""
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    monkeypatch.setenv("OPENMETEO__ARCHIVE_URL", "")
    monkeypatch.setenv("OPENMETEO__PROFILE", "autonomous")
    get_settings.cache_clear()
    try:
        fonte = OpenMeteoWeatherSource(_Client())
        assert fonte.provenance(endpoint="forecast").self_hosted is True
        assert fonte.provenance(endpoint="archive").self_hosted is True
    finally:
        get_settings.cache_clear()


async def test_le_letture_passano_al_client() -> None:
    client = _Client()
    fonte = OpenMeteoWeatherSource(client)
    nodi = [(16.0, 40.0)]
    assert (
        await fonte.antecedent_rain(
            aoi_id="a", bbox=(16.0, 40.0, 16.1, 40.1), as_of=_VT.date(), days=30
        )
        == 42.0
    )
    await fonte.rain_grid(nodes=nodi, window_start=_VT - timedelta(hours=1), window_end=_VT)
    await fonte.fire_weather_grid(
        nodes=nodi, window_start=_VT - timedelta(hours=1), window_end=_VT, archive=True
    )
    assert [c["use_archive"] for c in client.grid_calls] == [False, True]


async def test_meteo_fetch_scrive_la_provenienza_nelle_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENMETEO__FORECAST_URL", "")
    monkeypatch.setenv("OPENMETEO__MODELS", "")
    get_settings.cache_clear()
    client = _Client()
    ex = MeteoFetchExecutor(source=OpenMeteoWeatherSource(client), window_hours=6)
    ctx = MonitoringContext(aoi_id="it-prova", valuation_time=_VT, bbox=(15.0, 37.95, 15.04, 38.0))
    out = await ex.run(ctx)
    assert out.notes["meteo"]["provider"] == "open-meteo"
    assert out.api_30_mm == 42.0
    assert out.rain_nodes and client.grid_calls[0]["use_archive"] is False


# ---------------------------------------------------------------------------
# Un'ora non misurata dentro la finestra della cumulata (#712)
# ---------------------------------------------------------------------------
def _cumulata() -> CumulataBlock:
    cumulata = trigger_cumulata(load_regional_thresholds())
    assert cumulata is not None
    return cumulata


def _finestra() -> int:
    # Le celle di prova non hanno riferimenti delle durate lunghe.
    return _cumulata().window_hours


def _bundle_e_punteggi(
    ctx: MonitoringContext, cumulata: CumulataBlock | None
) -> tuple[list[str], dict[str, RiskScore[ComponentBreakdown]]]:
    engine = MultiFactorScoringEngine()
    bundles = assemble_bundles(ctx, trigger=cumulata)
    return [b.model_dump_json() for b in bundles], {b.cell_id: engine.score(b) for b in bundles}


@pytest.mark.parametrize("scenario", _scenari())
def test_con_dati_completi_la_finestra_d_innesco_non_cambia_nulla(
    scenario: list[list[float | None]],
) -> None:
    ctx = _ctx([_parse_hourly(_payload(valori)) for valori in scenario])
    bundle_prima, punteggi_prima = _bundle_e_punteggi(ctx, None)
    bundle_dopo, punteggi_dopo = _bundle_e_punteggi(ctx, _cumulata())
    assert bundle_dopo == bundle_prima
    assert {c: r.model_dump_json() for c, r in punteggi_dopo.items()} == {
        c: r.model_dump_json() for c, r in punteggi_prima.items()
    }


@pytest.mark.parametrize("ora_mancante", [_ORE, _ORE - 10, _ORE + 1 - _finestra()])
def test_un_ora_mancante_nella_finestra_rende_la_cumulata_non_misurata(
    ora_mancante: int,
) -> None:
    """La coda oltre l'orizzonte del modello: una cumulata parziale non è un innesco basso."""
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[ora_mancante] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])

    _, prima = _bundle_e_punteggi(ctx, None)
    _, dopo = _bundle_e_punteggi(ctx, _cumulata())

    # Prima: la cumulata delle ore presenti, misurata, e il cancello chiuso.
    assert prima["c-ovest"].breakdown.meteo_terms.cumulata_norm is not None
    assert prima["c-ovest"].breakdown.measured()
    # Dopo: la cumulata non è letta e la cella è «non misurato», mai asciutta.
    for cella in ("c-ovest", "c-est"):
        assert dopo[cella].breakdown.meteo_terms.cumulata_norm is None
        assert not dopo[cella].breakdown.measured()
    # Una cella senza riferimento resta su Caine, che tiene già l'ora mancante.
    assert dopo["c-senza-rif"].model_dump_json() == prima["c-senza-rif"].model_dump_json()


def test_un_ora_mancante_fuori_dalla_finestra_non_cambia_nulla() -> None:
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE - _finestra()] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    bundle_prima, prima = _bundle_e_punteggi(ctx, None)
    bundle_dopo, dopo = _bundle_e_punteggi(ctx, _cumulata())
    assert bundle_dopo == bundle_prima
    assert {c: r.model_dump_json() for c, r in dopo.items()} == {
        c: r.model_dump_json() for c, r in prima.items()
    }
    assert dopo["c-ovest"].breakdown.meteo_terms.cumulata_norm is not None
    assert dopo["c-ovest"].breakdown.measured()


@pytest.mark.parametrize("pericolo", [HazardType.FLOOD, HazardType.WILDFIRE])
def test_gli_altri_pericoli_non_hanno_finestra_d_innesco(pericolo: HazardType) -> None:
    assert trigger_cumulata(load_hazard_thresholds(pericolo)) is None


def test_una_durata_lunga_conta_solo_dove_la_cella_ha_il_suo_riferimento() -> None:
    cumulata = _cumulata().model_copy(update={"window_hours": 24, "durate_lunghe": [48]})
    senza = StaticFactors(cell_id="a", pioggia_riferimento_mm=40.0)
    con = senza.model_copy(update={"pioggia_riferimento_lunghe_mm": {48: 80.0}})
    assert trigger_window_hours(cumulata, senza) == 24
    assert trigger_window_hours(cumulata, con) == 48
    assert trigger_window_hours(cumulata, StaticFactors(cell_id="b")) is None

    # Un'ora mancante a 38 ore: dentro le 48 della cella che le usa, fuori dalle 24.
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE - 38] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    statici = dict(ctx.static_by_cell)
    statici["c-est"] = statici["c-est"].model_copy(
        update={"pioggia_riferimento_lunghe_mm": {48: 80.0}}
    )
    ctx = ctx.with_update(static_by_cell=statici)
    _, prima = _bundle_e_punteggi(ctx, None)
    _, dopo = _bundle_e_punteggi(ctx, cumulata)
    assert dopo["c-ovest"].model_dump_json() == prima["c-ovest"].model_dump_json()
    assert not dopo["c-est"].breakdown.measured()


def test_lo_sweep_frane_segna_non_misurata_la_cella_con_la_coda_mancante() -> None:
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    records = {r.cell_id: r for r in RiskScoringExecutor()._score_all(ctx)}
    assert not records["c-ovest"].breakdown.measured()
    assert records["c-senza-rif"].breakdown.measured()


# ---------------------------------------------------------------------------
# Gli sfidanti leggono le ore non misurate come il campione (#712)
# ---------------------------------------------------------------------------
class _SfidanteFinto(ScoringEngine[ComponentBreakdown]):
    """Il V1 come sfidante, con la riga di feature che lo shadow persiste."""

    model_uri = "test://sfidante"
    model_version = "v0"

    def __init__(self) -> None:
        self._v1 = MultiFactorScoringEngine()

    def score(self, bundle: CellFeatureBundle) -> RiskScore[ComponentBreakdown]:
        return self._v1.score(bundle)

    def feature_row(self, bundle: CellFeatureBundle) -> dict[str, float | None]:
        return {"rain.total_mm": bundle.dynamic.rainfall.total_mm}


async def _righe_shadow(
    monkeypatch: pytest.MonkeyPatch,
    ctx: MonitoringContext,
    *,
    regola: bool,
    hazard: HazardType = HazardType.LANDSLIDE,
) -> dict[str, str]:
    scritte: list[ModelRunRow] = []

    async def _insert_many(rows: list[ModelRunRow]) -> int:
        scritte.extend(rows)
        return len(rows)

    monkeypatch.setattr(shadow_mod, "insert_model_runs", _insert_many)
    executor = shadow_mod.ShadowChallengerExecutor(_SfidanteFinto(), hazard=hazard)
    if not regola:
        # Lo shadow di prima: nessuna cumulata d'innesco.
        executor._trigger = None
    await executor.run(ctx)
    return {r.cell_id: json.dumps(asdict(r), default=str, sort_keys=True) for r in scritte}


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", _scenari())
async def test_con_dati_completi_lo_shadow_scrive_le_stesse_righe(
    monkeypatch: pytest.MonkeyPatch, scenario: list[list[float | None]]
) -> None:
    ctx = _ctx([_parse_hourly(_payload(valori)) for valori in scenario])
    prima = await _righe_shadow(monkeypatch, ctx, regola=False)
    dopo = await _righe_shadow(monkeypatch, ctx, regola=True)
    assert set(dopo) == set(_CELLE)
    assert dopo == prima


@pytest.mark.asyncio
async def test_lo_shadow_salta_la_cella_che_il_campione_dice_non_misurata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Niente riga in `model_runs`: né confronto col campione né deriva sugli zeri."""
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    campione = {r.cell_id: r for r in RiskScoringExecutor()._score_all(ctx)}

    righe = await _righe_shadow(monkeypatch, ctx, regola=True)

    assert set(righe) == {c for c, r in campione.items() if r.breakdown.measured()}
    assert set(righe) == {"c-senza-rif"}
    # La cella su Caine resta identica a prima.
    prima = await _righe_shadow(monkeypatch, ctx, regola=False)
    assert righe["c-senza-rif"] == prima["c-senza-rif"]


@pytest.mark.asyncio
async def test_lo_shadow_degli_altri_pericoli_non_salta_nulla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _ctx([[] for _ in _NODI])
    righe = await _righe_shadow(monkeypatch, ctx, regola=True, hazard=HazardType.WILDFIRE)
    assert set(righe) == set(_CELLE)


@pytest.mark.parametrize("scenario", _scenari())
def test_con_dati_completi_lo_sfidante_della_previsione_non_cambia(
    scenario: list[list[float | None]],
) -> None:
    ctx = _ctx([_parse_hourly(_payload(valori)) for valori in scenario])
    sfidante = _SfidanteFinto()
    prima = {b.cell_id: sfidante.score(b).score for b in assemble_bundles(ctx)}
    assert challenger_scores(ctx, sfidante, HazardType.LANDSLIDE) == prima


def test_lo_sfidante_della_previsione_salta_la_cella_non_misurata() -> None:
    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    punteggi = challenger_scores(ctx, _SfidanteFinto(), HazardType.LANDSLIDE)
    assert set(punteggi) == {"c-senza-rif"}


def test_il_motore_ml_non_solleva_sulla_serie_svuotata_ma_legge_zero() -> None:
    """Perché lo sfidante salta la cella: il motore ML non dice «non misurato»."""
    from limen.core.scoring.ml_engine import _bundle_to_feature_row

    valori: list[float | None] = [0.5] * (_ORE + 1)
    valori[_ORE] = None
    ctx = _ctx([_parse_hourly(_payload(valori)) for _ in _NODI])
    bundle = {b.cell_id: b for b in assemble_bundles(ctx, trigger=_cumulata())}["c-ovest"]
    assert not bundle.dynamic.rainfall.measured
    assert rain_not_read(bundle, _cumulata())
    nomi = ["rain.rain_24h_mm", "rain.rain_72h_mm", "rain.max_i_24h_mmh"]
    assert _bundle_to_feature_row(bundle, names=nomi) == [0.0, 0.0, 0.0]
