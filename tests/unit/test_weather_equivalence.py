"""L'equivalenza di due fonti meteo (#860): metriche, classi, tolleranze dallo YAML.

Fonti finte, nessuna rete, nessun database: i motori sono quelli puri.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from limen.cli import weather_equivalence as cli
from limen.config.settings import get_settings
from limen.core import weather_equivalence as we
from limen.core.models.hazard import HazardType
from limen.core.models.risk import (
    CellFeatureBundle,
    ComponentBreakdown,
    RiskLevel,
    RiskScore,
    StaticFactors,
)
from limen.core.scoring.regional_thresholds import WildfireThresholds, load_hazard_thresholds
from limen.integrations.openmeteo import run_archive as ra
from limen.integrations.openmeteo.dtos import WeatherSample

T0 = datetime(2026, 11, 20, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _settings_pulite(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for k in (
        "OPENMETEO__PROFILE",
        "OPENMETEO__INSTANCE_URL",
        "OPENMETEO__FORECAST_URL",
        "OPENMETEO__ARCHIVE_URL",
        "OPENMETEO__MODELS",
    ):
        monkeypatch.setenv(k, "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _hours(n: int) -> list[datetime]:
    return [T0 + timedelta(hours=h) for h in range(n)]


def _wildfire() -> WildfireThresholds:
    t = load_hazard_thresholds(HazardType.WILDFIRE)
    assert isinstance(t, WildfireThresholds)
    return t


# ---------------------------------------------------------------------------
# Metriche
# ---------------------------------------------------------------------------
def test_le_metriche_si_calcolano_sulle_sole_coppie_complete() -> None:
    m = we.pair_metrics("rain_1h", [0.0, 1.0, 2.0, None], [0.1, 1.0, 3.0, 1.0], wet_threshold=0.1)
    assert m.pairs == 3
    assert (m.missing_a, m.missing_b) == (1, 0)
    assert m.bias == pytest.approx(1.1 / 3)
    assert m.mae == pytest.approx(1.1 / 3)
    assert m.max_abs_diff == pytest.approx(1.0)
    assert m.rel_bias == pytest.approx((4.1 - 3.0) / 3.0)
    # 0,0 contro 0,1: asciutto contro bagnato; le altre due bagnate tutte e due.
    assert m.wet_dry_agreement == pytest.approx(2 / 3)
    assert m.missing_share == pytest.approx(1 / 4)


def test_una_cumulata_con_un_buco_non_e_un_numero() -> None:
    assert we.rolling_sum([1.0, 2.0, None, 4.0, 5.0], 2) == [None, 3.0, None, None, 9.0]


def test_i_posti_prima_della_finestra_non_sono_ore_mancanti() -> None:
    hours = _hours(48)
    a = we.align([WeatherSample(timestamp=h, precipitation_mm=1.0) for h in hours], hours)
    b = we.align([WeatherSample(timestamp=h, precipitation_mm=1.0) for h in hours], hours)
    metrics = we.compare([a], [b], hours, we.load_config(), noon_hour=11)
    assert metrics["rain_24h"].expected == 48 - 23
    assert metrics["rain_24h"].missing_a == 0
    assert metrics["rain_24h"].bias == 0.0
    # 48 ore non bastano per 72 né per 30 giorni: niente coppie, niente mancanti.
    assert metrics["rain_72h"].pairs == 0
    assert metrics["api_30"].expected == 0
    # Fonti di sola pioggia: il meteo d'incendio non è misurato, non è uguale.
    assert not metrics["fwi_temperature_c"].applicable


def test_le_ore_assenti_da_una_fonte_si_contano_per_quella_fonte() -> None:
    hours = _hours(24)
    a = we.align([WeatherSample(timestamp=h, precipitation_mm=0.5) for h in hours], hours)
    b = we.align([WeatherSample(timestamp=h, precipitation_mm=0.5) for h in hours[:20]], hours)
    m = we.compare([a], [b], hours, we.load_config(), noon_hour=11)["rain_1h"]
    assert (m.missing_a, m.missing_b, m.pairs) == (0, 4, 20)


def test_il_mezzogiorno_fwi_legge_l_ora_configurata() -> None:
    hours = _hours(48)
    samples_a = [
        WeatherSample(
            timestamp=h,
            precipitation_mm=0.0,
            temperature_c=float(h.hour),
            relative_humidity_pct=50.0,
            wind_speed_kmh=10.0,
        )
        for h in hours
    ]
    samples_b = [
        s.model_copy(update={"temperature_c": (s.temperature_c or 0) + 1}) for s in samples_a
    ]
    m = we.compare(
        [we.align(samples_a, hours)],
        [we.align(samples_b, hours)],
        hours,
        we.load_config(),
        noon_hour=11,
    )
    assert m["fwi_temperature_c"].pairs == 2
    assert m["fwi_temperature_c"].bias == pytest.approx(1.0)
    # Il primo mezzogiorno non ha 24 ore di pioggia alle spalle.
    assert m["fwi_rain_24h_mm"].pairs == 1


# ---------------------------------------------------------------------------
# Effetto a valle
# ---------------------------------------------------------------------------
class _RainEngine:
    """Classe dalla pioggia dell'alluvione: Low sotto 10 mm, High sopra."""

    def _one(self, bundle: CellFeatureBundle) -> RiskScore[ComponentBreakdown]:
        rain = bundle.dynamic.flood_forecast_rain_72h_mm or 0.0
        level = RiskLevel.High if rain >= 10.0 else RiskLevel.Low
        return RiskScore[ComponentBreakdown].model_construct(
            score=0.0, level=level, breakdown=_Measured(), model_version="finto"
        )

    def score(self, bundle: CellFeatureBundle) -> RiskScore[ComponentBreakdown]:
        return self._one(bundle)

    def score_many(
        self, bundles: Sequence[CellFeatureBundle]
    ) -> Sequence[RiskScore[ComponentBreakdown]]:
        return [self._one(b) for b in bundles]


class _Measured:
    def measured(self) -> bool:
        return True


def _bundle(cell: str, rain72: float | None) -> CellFeatureBundle:
    dyn = we.DynamicInputs(valuation_time=T0, flood_forecast_rain_72h_mm=rain72)
    return CellFeatureBundle(
        aoi_id="it-puglia", cell_id=cell, static=StaticFactors(cell_id=cell), dynamic=dyn
    )


def test_il_conto_delle_classi_cambiate() -> None:
    pairs = [
        (_bundle("a", 5.0), _bundle("a", 15.0)),  # Low -> High
        (_bundle("b", 20.0), _bundle("b", 2.0)),  # High -> Low
        (_bundle("c", 1.0), _bundle("c", 2.0)),  # resta Low
        (_bundle("d", 30.0), _bundle("d", 40.0)),  # resta High
    ]
    c = we.class_changes(HazardType.FLOOD, _RainEngine(), pairs)
    assert (c.cells, c.changed, c.up, c.down) == (4, 2, 1, 1)
    assert c.share == pytest.approx(0.5)
    assert c.transitions == {"High->Low": 1, "Low->High": 1}


def test_stessa_fonte_nessuna_classe_cambia_con_i_motori_veri() -> None:
    hours = _hours(96)
    samples = [
        WeatherSample(
            timestamp=h,
            precipitation_mm=3.0 if 40 <= i < 60 else 0.0,
            temperature_c=25.0,
            relative_humidity_pct=30.0,
            wind_speed_kmh=15.0,
        )
        for i, h in enumerate(hours)
    ]
    aligned = we.align(samples, hours)
    node = (16.75, 41.0)
    statics = {node: [StaticFactors(cell_id=f"c{i}", slope_deg=20.0 + i) for i in range(3)]}
    changes = cli.downstream(
        aoi_id="it-puglia",
        nodes=[node],
        cells=statics,
        raw_a=[samples],
        raw_b=[samples],
        aligned_a=[aligned],
        aligned_b=[aligned],
        hours=hours,
        valuation=we.valuation_index(len(hours), 0),
        config=we.load_config(),
        wildfire=_wildfire(),
        engines=cli.production_engines(),
    )
    assert {c.hazard for c in changes} == {
        HazardType.LANDSLIDE,
        HazardType.FLOOD,
        HazardType.WILDFIRE,
    }
    assert all(c.cells == 3 and c.changed == 0 for c in changes)


def test_gli_ingressi_dinamici_dalla_fonte() -> None:
    hours = _hours(30 * 24 + 72)
    a = we.align([WeatherSample(timestamp=h, precipitation_mm=1.0) for h in hours], hours)
    windows = we.load_config().windows
    v = we.valuation_index(len(hours), 72)
    dyn = we.build_dynamic(a, hours, valuation=v, windows=windows)
    assert dyn.valuation_time == hours[v]
    assert dyn.api_30_mm == pytest.approx(720.0)
    assert dyn.flood_forecast_rain_72h_mm == pytest.approx(72.0)
    assert len(dyn.rainfall.samples) == v + 1


# ---------------------------------------------------------------------------
# Tolleranze
# ---------------------------------------------------------------------------
def _metrics(bias: float) -> dict[str, we.VariableMetrics]:
    return {
        name: we.VariableMetrics(
            variable=name,
            applicable=True,
            expected=100,
            pairs=100,
            bias=bias,
            rel_bias=0.0,
            mae=abs(bias),
            max_abs_diff=abs(bias),
            wet_dry_agreement=1.0,
        )
        for name in ("rain_1h", "rain_24h", "rain_72h")
    }


def test_il_verdetto_go_no_go_inconcludente() -> None:
    cfg = we.load_config()
    assert we.evaluate(_metrics(0.0), [], cfg).outcome == "GO"
    nogo = we.evaluate(_metrics(0.5), [], cfg)
    assert nogo.outcome == "NO-GO"
    assert any(r.startswith("rain_1h.bias") for r in nogo.reasons)
    missing = _metrics(0.0)
    missing["rain_72h"] = we.VariableMetrics(variable="rain_72h", applicable=True)
    assert we.evaluate(missing, [], cfg).outcome == "INCONCLUSIVE"


def test_le_classi_cambiate_oltre_la_soglia_sono_no_go() -> None:
    change = we.ClassChange(hazard=HazardType.LANDSLIDE, cells=100, changed=5, up=5)
    verdict = we.evaluate(_metrics(0.0), [change], we.load_config())
    assert verdict.outcome == "NO-GO"
    assert "landslide.class_change_share" in verdict.reasons[0]


def test_le_tolleranze_vengono_dallo_yaml(tmp_path: Path) -> None:
    doc = yaml.safe_load(we.config_text())
    doc["variables"]["rain_1h"]["max_abs_bias"] = 1.0
    doc["variables"]["rain_1h"]["max_mae"] = 1.0
    doc["downstream"]["max_class_change_share"]["landslide"] = 0.10
    path = tmp_path / "tolleranze.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    cfg = we.load_config(path)
    change = we.ClassChange(hazard=HazardType.LANDSLIDE, cells=100, changed=5, up=5)
    metrics = _metrics(0.5)
    for name in ("rain_24h", "rain_72h"):
        metrics[name] = _metrics(0.0)[name]
    assert we.evaluate(metrics, [change], we.load_config()).outcome == "NO-GO"
    assert we.evaluate(metrics, [change], cfg).outcome == "GO"


def test_una_variabile_sconosciuta_nello_yaml_e_un_errore(tmp_path: Path) -> None:
    doc = yaml.safe_load(we.config_text())
    doc["variables"]["neve"] = {"max_mae": 1.0}
    path = tmp_path / "x.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    with pytest.raises(ValueError, match="neve"):
        we.load_config(path)


# ---------------------------------------------------------------------------
# Nodi, fonti, report
# ---------------------------------------------------------------------------
def test_campione_e_celle_sono_riproducibili() -> None:
    cands = [(6.0 + 0.25 * i, 40.0) for i in range(50)]
    assert we.sample_nodes(cands, 5, 860) == we.sample_nodes(list(reversed(cands)), 5, 860)
    assert len(we.sample_nodes(cands, 5, 860)) == 5
    cells = [(StaticFactors(cell_id=f"c{i}"), 16.76, 41.01) for i in range(10)]
    grouped = we.cells_by_node(cells, [(16.75, 41.0)], max_per_node=4, seed=1)
    assert len(grouped[(16.75, 41.0)]) == 4


class _Fake:
    def __init__(self, label: str, rain: float, fire: bool = False) -> None:
        self.label = label
        self.rain = rain
        self.fire = fire

    def provenance(self) -> dict[str, Any]:
        return {"provider": "finto"}

    async def hourly(
        self, nodes: list[we.Node], start: datetime, end: datetime
    ) -> list[list[WeatherSample]]:
        hours = cli.hour_range(start, end)
        return [
            [WeatherSample(timestamp=h, precipitation_mm=self.rain) for h in hours] for _ in nodes
        ]


async def test_misura_con_fonti_finte_e_report() -> None:
    hours = _hours(96)
    node = (16.75, 41.0)
    m = await cli.measure(
        source_a=_Fake("A", 0.0),
        source_b=_Fake("B", 0.5),
        nodes=[node],
        hours=hours,
        valuation=we.valuation_index(len(hours), 0),
        config=we.load_config(),
        wildfire=_wildfire(),
        aoi_id="it-puglia",
        cells={node: [StaticFactors(cell_id="c1"), StaticFactors(cell_id="c2")]},
        engines={HazardType.FLOOD: _RainEngine()},
    )
    metrics, changes, verdict = m.metrics, m.changes, m.verdict
    assert metrics["rain_1h"].bias == pytest.approx(0.5)
    # 72 h per 0,5 mm = 36 mm contro 0: le due celle passano da Low a High.
    assert [(c.hazard, c.changed) for c in changes] == [(HazardType.FLOOD, 2)]
    assert verdict.outcome == "NO-GO"
    doc = we.report_json(
        header={
            "mode": "public-instance",
            "label_a": "A",
            "label_b": "B",
            "window": {"start": "s", "end": "e", "valuation": "v"},
            "nodes": 1,
            "seed": 860,
            "aoi": "it-puglia",
            "config_version": "v",
            "config_sha256": "0" * 64,
        },
        metrics=metrics,
        downstream=changes,
        verdict=verdict,
    )
    assert doc["downstream"][0]["share"] == 1.0
    assert doc["consumers"]["flood"]["class_change_failing"] is True
    md = we.report_markdown(doc)
    assert "**Esito: NO-GO**" in md
    assert "| flood | 2 | 2 |" in md


async def test_l_endpoint_open_meteo_chiede_a_lotti_di_cento() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        n = len(request.url.params["latitude"].split(","))
        point = {"hourly": {"time": ["2026-11-20T00:00"], "precipitation": [0.2]}}
        return httpx.Response(200, json=[point] * n if n > 1 else point)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        src = cli.OpenMeteoEndpoint(
            "instance", "http://openmeteo:8080/v1/forecast", "ecmwf_ifs025", client=client
        )
        nodes = [(6.0 + 0.25 * i, 40.0) for i in range(150)]
        out = await src.hourly(nodes, T0, T0)
    assert [len(r.url.params["latitude"].split(",")) for r in requests] == [100, 50]
    assert requests[0].url.params["models"] == "ecmwf_ifs025"
    assert "temperature_2m" in requests[0].url.params["hourly"]
    assert len(out) == 150 and out[0][0].precipitation_mm == pytest.approx(0.2)


async def test_un_lotto_che_fallisce_da_serie_vuote_non_zeri() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": True, "reason": "modello"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        src = cli.OpenMeteoEndpoint(
            "public", "https://api.open-meteo.com/v1/forecast", None, client=client
        )
        out = await src.hourly([(16.75, 41.0), (16.5, 41.0)], T0, T0)
    assert out == [[], []]


async def test_la_corsa_archiviata_si_legge_senza_rete(tmp_path: Path) -> None:
    run = datetime(2026, 12, 7, 12, tzinfo=UTC)
    ra.write_run(
        tmp_path,
        "ecmwf_ifs025",
        run,
        start="2026-12-07T12:00",
        series={(16.75, 41.0): [0.0, 1.2, None]},
        source="http://openmeteo:8080/v1/forecast",
        retrieved_at=run,
    )
    archived = ra.read_run(tmp_path, "ecmwf_ifs025", run)
    assert archived is not None
    assert cli.latest_run(tmp_path, "ecmwf_ifs025") == run
    src = cli.RunArchiveSource("run-archive", archived)
    hours = src.hours()
    assert len(hours) == 3
    out = await src.hourly([(16.75, 41.0), (16.5, 41.0)], hours[0], hours[-1])
    assert [s.precipitation_mm for s in out[0]] == [0.0, 1.2, None]
    assert out[1] == []


async def test_senza_istanza_il_confronto_non_parte(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path))
    assert await cli.run(compare="public-instance") == 2
    assert not list(tmp_path.iterdir())


# --- nel laboratorio (obiettivo #850) ---------------------------------------


def test_lab_options_come_from_the_typed_variables() -> None:
    env = {
        "LIMEN_WEATHER_EQUIVALENCE_COMPARE": "public-instance",
        "LIMEN_WEATHER_EQUIVALENCE_NODES": "12",
        "LIMEN_WEATHER_EQUIVALENCE_AOI": "it-liguria",
    }
    o = cli.options(env, compare=None, aoi=None, nodes=None, endpoint=None)
    assert isinstance(o, cli.Options)
    assert (o.compare, o.nodes, o.aoi, o.endpoint) == (
        "public-instance",
        12,
        "it-liguria",
        "forecast",
    )
    # A mano vincono le opzioni.
    o = cli.options(env, compare="instance-archive", aoi=None, nodes=3, endpoint="archive")
    assert isinstance(o, cli.Options)
    assert (o.compare, o.nodes, o.endpoint) == ("instance-archive", 3, "archive")
    assert isinstance(cli.options({}, compare=None, aoi=None, nodes=None, endpoint=None), str)


def test_in_the_lab_a_verdict_is_an_outcome_not_a_failure() -> None:
    lab = {"LIMEN_WEATHER_EQUIVALENCE_EXIT": "report"}
    assert [cli.lab_exit(c, lab) for c in (0, 1, 2, 3)] == [0, 0, 2, 0]
    assert [cli.lab_exit(c, {}) for c in (0, 1, 2, 3)] == [0, 1, 2, 3]


def test_report_exit_only_without_compare_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Una EXIT=report rimasta esportata nella shell non cambia i codici a mano.
    from limen.cli import main as entry

    async def no_go(**_: Any) -> int:
        return 1

    monkeypatch.setattr(entry, "_run_weather_equivalence", no_go)
    monkeypatch.setenv("LIMEN_WEATHER_EQUIVALENCE_EXIT", "report")
    monkeypatch.setenv("LIMEN_WEATHER_EQUIVALENCE_COMPARE", "public-instance")
    assert entry.main(["weather-equivalence", "--compare", "public-instance"]) == 1
    assert entry.main(["weather-equivalence"]) == 0


def test_the_lab_command_requires_the_report_exit() -> None:
    from limen.core.lab import ParametriNonValidiError, valida

    ok = {
        "LIMEN_WEATHER_EQUIVALENCE_COMPARE": "public-instance",
        "LIMEN_WEATHER_EQUIVALENCE_EXIT": "report",
    }
    assert valida("weather-equivalence", ok, []) == ok
    with pytest.raises(ParametriNonValidiError, match="EXIT"):
        valida("weather-equivalence", {"LIMEN_WEATHER_EQUIVALENCE_COMPARE": "public-instance"}, [])
    with pytest.raises(ParametriNonValidiError):
        valida(
            "weather-equivalence",
            {**ok, "LIMEN_WEATHER_EQUIVALENCE_COMPARE": "instance-cds"},
            [],
        )


# ---------------------------------------------------------------------------
# Ripartizioni, skill contro le osservazioni, intervallo (residui #860)
# ---------------------------------------------------------------------------
SUD: we.Node = (16.75, 41.0)
NORD: we.Node = (9.0, 45.0)


def _aligned(rain: float, hours: Sequence[datetime]) -> we.Aligned:
    return we.align([WeatherSample(timestamp=h, precipitation_mm=rain) for h in hours], hours)


def _header() -> dict[str, Any]:
    return {
        "mode": "instance-archive",
        "label_a": "run-archive",
        "label_b": "instance",
        "window": {"start": "s", "end": "e", "valuation": "v"},
        "nodes": 1,
        "seed": 860,
        "aoi": None,
        "config_version": "v",
        "config_sha256": "0" * 64,
    }


def test_le_ripartizioni_per_regione_stagione_e_anticipo() -> None:
    hours = _hours(96)
    bd = we.breakdowns(
        [SUD, NORD],
        [_aligned(0.0, hours), _aligned(0.0, hours)],
        [_aligned(0.5, hours), _aligned(0.5, hours)],
        hours,
        we.load_config(),
        noon_hour=12,
        lead_origin=hours[23],
    )
    region, season, lead = bd["region"], bd["season"], bd["lead_hours"]
    assert region is not None and season is not None and lead is not None
    assert set(region) == {"sud", "nord"}
    sud = region["sud"]["rain_1h"]
    assert sud is not None and sud.pairs == 96 and sud.bias == pytest.approx(0.5)
    assert set(season) == {"SON"}
    assert list(lead) == ["0-24", "24-48", "48-72"]
    first = lead["0-24"]["rain_1h"]
    assert first is not None and first.pairs == 48
    # Le 72 ore dopo la corsa finiscono a hours[95]: la terza fascia è piena.
    third = lead["48-72"]["rain_1h"]
    assert third is not None and third.pairs == 48
    acc = lead["0-24"]["rain_24h"]
    assert acc is not None and acc.pairs == 48


def test_una_cella_con_poche_coppie_e_null_mai_zero() -> None:
    hours = _hours(96)
    cfg = we.load_config()
    strict = cfg.model_copy(
        update={"breakdowns": cfg.breakdowns.model_copy(update={"min_pairs": 10_000})}
    )
    bd = we.breakdowns(
        [SUD],
        [_aligned(0.0, hours)],
        [_aligned(0.5, hours)],
        hours,
        strict,
        noon_hour=12,
        lead_origin=None,
    )
    assert bd["lead_hours"] is None
    region = bd["region"]
    assert region is not None
    assert region["sud"] == {"rain_1h": None, "rain_24h": None}
    doc = we.report_json(
        header=_header(),
        metrics={},
        downstream=[],
        verdict=we.Verdict("GO", (), ()),
        breakdown=bd,
    )
    assert doc["breakdowns"]["region"]["sud"]["rain_1h"] is None
    assert doc["breakdowns"]["lead_hours"] is None
    md = we.report_markdown(doc)
    assert "| sud | rain_1h | — |" in md
    assert "Non ripartibile" in md


def test_il_verdetto_globale_non_cambia_con_le_ripartizioni() -> None:
    hours = _hours(96)
    cfg = we.load_config()
    a, b = [_aligned(0.0, hours)], [_aligned(0.5, hours)]
    metrics = we.compare(a, b, hours, cfg, noon_hour=12)
    verdict = we.evaluate(metrics, [], cfg)
    plain = we.report_json(header=_header(), metrics=metrics, downstream=[], verdict=verdict)
    n, diff = we.difference_interval(a, b, hours, cfg, noon_hour=12)
    rich = we.report_json(
        header=_header(),
        metrics=metrics,
        downstream=[],
        verdict=verdict,
        breakdown=we.breakdowns([SUD], a, b, hours, cfg, noon_hour=12, lead_origin=hours[0]),
        interval=we.interval_doc(n, diff, cfg.interval),
    )
    assert rich["verdict"] == plain["verdict"]
    assert rich["variables"] == plain["variables"]
    assert rich["difference_interval"]["variable"] == "rain_1h"
    assert "## Intervallo della differenza" in we.report_markdown(rich)


def test_l_intervallo_della_differenza_a_cluster_per_giorno() -> None:
    hours = _hours(96)
    cfg = we.load_config()
    n, i = we.difference_interval(
        [_aligned(0.0, hours)], [_aligned(0.5, hours)], hours, cfg, noon_hour=12
    )
    assert n == 96
    assert (i.stima, i.basso, i.alto) == pytest.approx((0.5, 0.5, 0.5))
    empty = we.align([], hours)
    n, i = we.difference_interval([empty], [_aligned(0.5, hours)], hours, cfg, noon_hour=12)
    assert n == 0 and i.stima is None and i.basso is None


def test_lo_yaml_delle_ripartizioni_si_valida(tmp_path: Path) -> None:
    raw = yaml.safe_load(we.config_text())
    for patch in (
        {"interval": {"variable": "fwi_temperature_c"}},
        {"breakdowns": {"lead_bands_hours": [48, 24]}},
        {"breakdowns": {"variables": ["fwi_wind_speed_kmh"]}},
        {"observations": {"fss_window_nodes": 2}},
    ):
        path = tmp_path / "eq.yaml"
        path.write_text(yaml.safe_dump({**raw, **patch}), "utf-8")
        with pytest.raises(ValueError):
            we.load_config(path)


def test_le_finestre_osservabili() -> None:
    hours = _hours(96)
    cfg = we.load_config()
    later = T0 + timedelta(days=30)
    # Una corsa passata: una finestra per fascia, che finisce alla fine della fascia.
    assert cli.observation_windows(hours, T0, cfg, now=later) == {
        "0-24": (24, 24, [T0 + timedelta(hours=24)]),
        "24-48": (24, 48, [T0 + timedelta(hours=48)]),
        "48-72": (24, 72, [T0 + timedelta(hours=72)]),
    }
    # Una previsione guarda avanti: niente è ancora caduto.
    assert all(not ends for *_, ends in cli.observation_windows(hours, T0, cfg, now=T0).values())
    # Una rianalisi: le finestre di 24 ore che finiscono alle 00 UTC.
    assert cli.observation_windows(hours, None, cfg, now=later) == {
        "analysis": (24, 0, [T0 + timedelta(days=d) for d in (1, 2, 3)])
    }


_LATTICE: list[we.Node] = [(16.0 + 0.25 * i, 40.5 + 0.25 * j) for i in range(4) for j in range(3)]


def _reader(value: float | None) -> cli.ObservationReader:
    def read(
        nodes: Sequence[we.Node], ends: Sequence[datetime], hours: int
    ) -> tuple[dict[datetime, list[float | None]], dict[str, Any]]:
        return {e: [value] * len(nodes) for e in ends}, {"blocks": len(ends) * hours // 3}

    return read


def test_la_skill_contro_le_osservazioni_per_fascia() -> None:
    hours = _hours(96)
    obs = cli.observed_skill(
        nodes=_LATTICE,
        hours=hours,
        aligned_a=[_aligned(1.0, hours) for _ in _LATTICE],
        aligned_b=[_aligned(0.0, hours) for _ in _LATTICE],
        lead_origin=T0,
        config=we.load_config(),
        now=T0 + timedelta(days=30),
        reader=_reader(24.0),
    )
    assert obs["available"] is True and obs["reason"] is None
    assert obs["source"] == "dpc-merging"
    band = obs["bands"]["24-48"]
    # A: 24 mm previsti e 24 caduti; B: niente previsto.
    assert band["a"] == {"pairs": 12, "csi": 1.0, "fss": 1.0, "brier": 0.0}
    assert band["b"] == {"pairs": 12, "csi": 0.0, "fss": 0.0, "brier": 1.0}
    doc = we.report_json(
        header=_header(),
        metrics={},
        downstream=[],
        verdict=we.Verdict("GO", (), ()),
        observations=obs,
    )
    md = we.report_markdown(doc)
    assert "## Skill contro le osservazioni" in md
    assert "| 24-48 | run-archive | 12 | 1.000 | 1.000 | 0.000 |" in md


def test_senza_osservazioni_le_chiavi_sono_nulle_e_il_report_dice_perche(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hours = _hours(96)
    later = T0 + timedelta(days=30)
    common: dict[str, Any] = {
        "nodes": _LATTICE,
        "hours": hours,
        "aligned_a": [_aligned(1.0, hours) for _ in _LATTICE],
        "aligned_b": [_aligned(1.0, hours) for _ in _LATTICE],
        "config": we.load_config(),
        "lead_origin": T0,
    }
    # Previsione: le finestre sono nel futuro.
    future = cli.observed_skill(**common, now=T0, reader=_reader(1.0))
    assert future["available"] is False and future["bands"] is None
    assert "nessuna finestra" in future["reason"]
    # Archivio radar non configurato.
    monkeypatch.setenv("RADAR_ARCHIVE__CARTELLA", "")
    get_settings.cache_clear()
    unset = cli.observed_skill(**common, now=later)
    assert unset["bands"] is None and "RADAR_ARCHIVE__CARTELLA" in unset["reason"]

    # Una lettura che si rompe degrada, non fa fallire la corsa.
    def broken(*_: Any) -> tuple[dict[datetime, list[float | None]], dict[str, Any]]:
        raise OSError("disco")

    bad = cli.observed_skill(**common, now=later, reader=broken)
    assert bad["bands"] is None and "OSError" in bad["reason"]
    # Il radar non ha misurato: coppie insufficienti, mai degli zeri.
    blind = cli.observed_skill(**common, now=later, reader=_reader(None))
    assert blind["bands"] is None and "coppie" in blind["reason"]
    doc = we.report_json(
        header=_header(),
        metrics={},
        downstream=[],
        verdict=we.Verdict("GO", (), ()),
        observations=blind,
    )
    assert "Non misurata (degradata)" in we.report_markdown(doc)
