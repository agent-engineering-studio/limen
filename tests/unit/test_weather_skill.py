"""La skill della pioggia (#827): metriche su campi sintetici, soglie dallo
YAML, fotogrammi corrotti esclusi e mai contati asciutti."""

from __future__ import annotations

import gzip
import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from affine import Affine
from dpc_radar import RainGrid
from dpc_radar.products import CUM3
from rasterio.crs import CRS

from limen.cli import weather_skill as cli
from limen.core import weather_skill as ws
from limen.integrations.dpc import skill_reference as ref

T0 = datetime(2026, 11, 10, tzinfo=UTC)


def _pair(
    f: float,
    o: float,
    *,
    model: str = "ecmwf_ifs025",
    node: ws.Node = (12.0, 42.0),
    end: datetime = T0,
    lead: int = 24,
    reference: ws.Reference = "merging",
) -> ws.Pair:
    return ws.Pair(
        model=model,
        lead_hours=lead,
        node=node,
        valid_end=end,
        forecast_mm=f,
        observed_mm=o,
        reference=reference,
        source="archive",
        region="centro",
        season=ws.season(end),
    )


# ---------------------------------------------------------------------------
# Metriche
# ---------------------------------------------------------------------------
def test_bias_mae_rmse() -> None:
    c = ws.continuous([_pair(10, 4), _pair(0, 2), _pair(5, 5)])
    assert c.n == 3
    assert c.bias == pytest.approx((6 - 2 + 0) / 3)
    assert c.mae == pytest.approx((6 + 2 + 0) / 3)
    assert c.rmse == pytest.approx(math.sqrt((36 + 4 + 0) / 3))


def test_tabella_di_contingenza_e_punteggi() -> None:
    # soglia 20: 2 colpiti, 1 mancato, 1 falso allarme, 2 negativi corretti
    pairs = [
        _pair(25, 30),
        _pair(20, 21),
        _pair(5, 40),
        _pair(30, 3),
        _pair(1, 0),
        _pair(19.9, 19.9),
    ]
    t = ws.contingency(pairs, 20.0)
    assert (t.hits, t.misses, t.false_alarms, t.correct_negatives) == (2, 1, 1, 2)
    assert t.pod == pytest.approx(2 / 3)
    assert t.far == pytest.approx(1 / 3)
    assert t.csi == pytest.approx(2 / 4)
    assert t.frequency_bias == pytest.approx(3 / 3)


def test_punteggi_senza_eventi_sono_none_non_zero() -> None:
    t = ws.contingency([_pair(0, 0), _pair(1, 2)], 40.0)
    assert t.pod is None and t.far is None and t.csi is None and t.frequency_bias is None


def test_fss_perfetto_e_spostato() -> None:
    nodes = [(12.0 + 0.25 * i, 42.0) for i in range(5)]
    obs = [0, 0, 30, 0, 0]
    perfect = [_pair(o, o, node=n) for n, o in zip(nodes, obs, strict=True)]
    assert ws.fss(perfect, 20.0, 1) == pytest.approx(1.0)
    shifted_f = [0, 30, 0, 0, 0]
    shifted = [_pair(f, o, node=n) for n, f, o in zip(nodes, shifted_f, obs, strict=True)]
    assert ws.fss(shifted, 20.0, 1) == pytest.approx(0.0)
    # Un vicinato di 3 nodi perdona lo spostamento di un nodo.
    assert ws.fss(shifted, 20.0, 3) > 0.5
    assert ws.fss([_pair(0, 0, node=n) for n in nodes], 20.0, 3) is None


def test_spread_skill_cresce_con_lo_scarto() -> None:
    pairs: list[ws.Pair] = []
    models = ("a", "b", "c")
    for k in range(10):
        node = (10.0 + 0.25 * k, 44.0)
        spread = float(k)
        for m, delta in zip(models, (-spread, 0.0, spread), strict=True):
            # la media dei tre è 10 + k: l'errore cresce con lo scarto
            pairs.append(_pair(10 + k + delta, 10.0, model=m, node=node))
    # un insieme con due soli modelli non conta
    pairs += [_pair(5, 0, model="a", node=(9.0, 40.0)), _pair(7, 0, model="b", node=(9.0, 40.0))]
    s = ws.spread_skill(pairs, min_members=3, bins=2)
    assert s.n == 10
    assert s.correlation == pytest.approx(1.0)
    assert s.bins[0].mean_abs_error < s.bins[1].mean_abs_error


def test_differenza_appaiata_sugli_stessi_nodi() -> None:
    pairs = []
    for d in range(5):
        end = T0 + timedelta(days=d)
        pairs += [
            _pair(12, 10, model="m", end=end),
            _pair(16, 10, model="ecmwf_ifs025", end=end),
        ]
    # una finestra del solo riferimento non entra nel confronto
    pairs.append(_pair(100, 0, model="ecmwf_ifs025", end=T0 + timedelta(days=9)))
    n, diff = ws.paired_mae_difference(pairs, "m", "ecmwf_ifs025", ws.BootstrapConfig())
    assert n == 5
    assert diff.stima == pytest.approx(-4.0)
    assert diff.basso == pytest.approx(-4.0) and diff.alto == pytest.approx(-4.0)


def test_window_sum_con_un_buco_e_none() -> None:
    hours = [T0 - timedelta(hours=k) for k in range(3)]
    assert ws.window_sum(dict.fromkeys(hours, 1.0), hours) == 3.0
    assert ws.window_sum({hours[0]: 1.0, hours[1]: None, hours[2]: 1.0}, hours) is None
    assert ws.window_sum({hours[0]: 1.0}, hours) is None


# ---------------------------------------------------------------------------
# Configurazione
# ---------------------------------------------------------------------------
def test_soglie_dallo_yaml_e_override(tmp_path: Path) -> None:
    cfg = ws.load_config()
    assert cfg.thresholds_mm["flood_pluvial"] == 40.0
    text = ws.config_text().replace("flood_pluvial: 40.0", "flood_pluvial: 33.0")
    p = tmp_path / "skill.yaml"
    p.write_text(text, encoding="utf-8")
    other = ws.load_config(p)
    assert other.thresholds_mm["flood_pluvial"] == 33.0
    # La stessa coppia cambia esito con la soglia dello YAML.
    pair = [_pair(35, 36)]
    doc_a = ws.summarize(pair, cfg, header={})
    doc_b = ws.summarize(pair, other, header={})
    assert doc_a["skill"][0]["categorical"]["flood_pluvial"]["hits"] == 0
    assert doc_b["skill"][0]["categorical"]["flood_pluvial"]["hits"] == 1


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("leads_hours: [24, 48, 72]", "leads_hours: [24, 36]"),
        ("valid_hours_utc: [0]", "valid_hours_utc: [3]"),
        ("baseline_model: ecmwf_ifs025", "baseline_model: altro"),
        ("windows_nodes: [1, 3, 5]", "windows_nodes: [2]"),
    ],
)
def test_configurazione_incoerente_rifiutata(tmp_path: Path, old: str, new: str) -> None:
    p = tmp_path / "skill.yaml"
    text = ws.config_text()
    assert old in text
    p.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError):
        ws.load_config(p)


# ---------------------------------------------------------------------------
# Verità «Merging»: blocchi corrotti
# ---------------------------------------------------------------------------
_TRANSFORM = Affine(0.01, 0.0, 11.0, 0.0, -0.01, 43.0)  # 11-13 E, 41-43 N
_NODE: ws.Node = (12.0, 42.0)


def _grid(t: datetime, value: float, *, bell: float | None = None) -> RainGrid:
    data = np.full((200, 200), value, dtype="float32")
    if bell is not None:
        data[90:110, 90:110] = bell  # 400 pixel intorno a (12, 42)
    return RainGrid(CUM3, t, data, _TRANSFORM, CRS.from_epsg(4326))


def _reader(frames: dict[datetime, RainGrid]) -> ref.FrameReader:
    def read(product: str, t: datetime) -> RainGrid | None:
        assert product == "CUM3"
        return frames.get(t)

    return read


def _blocks(end: datetime, n: int = 9) -> list[datetime]:
    return [end - timedelta(hours=3 * k) for k in range(n)]


def _windows(frames: dict[datetime, RainGrid]) -> tuple[list[float | None], ref.QualityCounts]:
    sums, counts = ref.merging_windows(
        _reader(frames),
        [_NODE],
        [T0],
        hours=24,
        max_step=150.0,
        half_deg=0.125,
        min_valid_share=0.5,
    )
    return sums[T0], counts


def test_otto_blocchi_puliti_sommano() -> None:
    frames = {t: _grid(t, 2.0) for t in _blocks(T0)}
    values, counts = _windows(frames)
    assert values == [pytest.approx(16.0)]
    assert counts.blocks == 8 and counts.rejected == 0 and counts.missing == 0


def test_blocco_rifiutato_esclude_la_finestra_mai_zero_ne_blocco_prima() -> None:
    frames = {t: _grid(t, 2.0) for t in _blocks(T0)}
    bad = T0 - timedelta(hours=9)
    frames[bad] = _grid(bad, 2.0, bell=5000.0)
    values, counts = _windows(frames)
    assert values == [None]
    assert counts.rejected == 1


def test_valori_oltre_il_record_non_misurati() -> None:
    # Senza un blocco precedente il controllo di salto non c'è; il record sì.
    frames = {t: _grid(t, 1.0) for t in _blocks(T0, 8)}
    first = T0 - timedelta(hours=21)
    frames[first] = RainGrid(
        CUM3, first, np.full((200, 200), 900.0, dtype="float32"), _TRANSFORM, CRS.from_epsg(4326)
    )
    values, counts = _windows(frames)
    assert values == [None]
    assert counts.beyond_record > 0


def test_blocco_mancante_esclude_la_finestra() -> None:
    frames = {t: _grid(t, 2.0) for t in _blocks(T0)}
    del frames[T0 - timedelta(hours=6)]
    values, counts = _windows(frames)
    assert values == [None]
    assert counts.missing == 1


def test_riquadro_con_pochi_pixel_validi_non_misurato() -> None:
    g = _grid(T0, 3.0)
    data = g.data.copy()
    data[:, :] = np.nan
    data[100, 100] = 3.0
    sparse = RainGrid(CUM3, T0, data, _TRANSFORM, CRS.from_epsg(4326))
    assert ref.box_means(sparse, [_NODE], half_deg=0.125, min_valid_share=0.5) == [None]
    assert ref.box_means(g, [_NODE, (30.0, 60.0)], half_deg=0.125, min_valid_share=0.5) == [
        pytest.approx(3.0),
        None,
    ]


# ---------------------------------------------------------------------------
# Comando: archivio delle corse, verità mancante, report
# ---------------------------------------------------------------------------
def _write_run(root: Path, model: str, run: datetime, node: ws.Node, values: list[float]) -> None:
    path = root / model / run.strftime("%Y/%m/%d") / f"{run:%H%M}Z.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "schema": 1,
        "model": model,
        "run": run.strftime("%Y-%m-%dT%H:%MZ"),
        "start": run.strftime("%Y-%m-%dT%H:%M"),
        "nodes": {f"{node[0]:.4f},{node[1]:.4f}": values},
    }
    path.write_bytes(gzip.compress(json.dumps(doc).encode()))


def test_previsione_dall_archivio_per_anticipo(tmp_path: Path) -> None:
    run = T0 - timedelta(hours=48)
    # 73 ore dalla corsa: la finestra +48 h sono le ore 25..48, 1 mm l'una
    values = [0.0] * 25 + [1.0] * 24 + [9.0] * 24
    _write_run(tmp_path, "ecmwf_ifs025", run, _NODE, values)
    f = cli.Forecasts()
    cli.from_archive(tmp_path, ["ecmwf_ifs025", "gfs_seamless"], [48, 72], [T0], f)
    assert f.archive_models == ["ecmwf_ifs025"]
    assert f.values == {("ecmwf_ifs025", 48, _NODE, T0): (24.0, "archive")}


def test_coppie_senza_verita_escluse_ed_era5_etichettata() -> None:
    cfg = ws.load_config()
    f = cli.Forecasts()
    other: ws.Node = (13.0, 41.0)
    lost: ws.Node = (14.0, 40.0)
    f.values = {
        ("ecmwf_ifs025", 24, _NODE, T0): (5.0, "archive"),
        ("ecmwf_ifs025", 24, other, T0): (7.0, "previous_runs"),
        ("ecmwf_ifs025", 24, lost, T0): (9.0, "archive"),
    }
    truth = cli.Truth(merging={(_NODE, T0): 4.0}, era5={(other, T0): 6.0})
    pairs = cli.pairs_from(f, truth, "auto", cfg)
    assert {(p.node, p.reference, p.observed_mm) for p in pairs} == {
        (_NODE, "merging", 4.0),
        (other, "era5", 6.0),
    }
    assert [p.node for p in cli.pairs_from(f, truth, "merging", cfg)] == [_NODE]
    assert [p.node for p in cli.pairs_from(f, truth, "era5", cfg)] == [other]


def test_report_separa_le_verita() -> None:
    cfg = ws.load_config()
    pairs = [_pair(5, 4), _pair(5, 1, reference="era5"), _pair(8, 4, model="gfs_seamless")]
    doc = ws.summarize(pairs, cfg, header={"start": "2026-11-01", "end": "2026-11-10"})
    keys = {(r["reference"], r["model"]) for r in doc["skill"]}
    assert keys == {
        ("merging", "ecmwf_ifs025"),
        ("era5", "ecmwf_ifs025"),
        ("merging", "gfs_seamless"),
    }
    gfs = next(r for r in doc["skill"] if r["model"] == "gfs_seamless")
    assert gfs["vs_baseline"]["mae_difference_mm"]["estimate"] == pytest.approx(3.0)
    md = ws.report_markdown(doc)
    assert "era5" in md and "merging" in md and "ERA5 è una rianalisi" in md
    json.dumps(doc)


def test_finestre_e_ore() -> None:
    ends = cli.window_ends(T0.date(), (T0 + timedelta(days=1)).date(), [0, 12])
    assert len(ends) == 4 and ends[0] == T0
    hours = cli.window_hours(T0)
    assert hours[0] == T0 - timedelta(hours=23) and hours[-1] == T0 and len(hours) == 24


async def test_comando_misura_e_scrive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for k in (
        "OPENMETEO__RUN_ARCHIVE_DIR",
        "RADAR_ARCHIVE__CARTELLA",
        "LIMEN_WEATHER_SKILL_CONFIG",
        "LIMEN_WEATHER_SKILL_REFERENCE",
        "LIMEN_WEATHER_SKILL_API_NODES",
    ):
        monkeypatch.setenv(k, "")
    archive = tmp_path / "corse"
    radar = tmp_path / "radar"
    run = T0 - timedelta(hours=24)
    _write_run(archive, "ecmwf_ifs025", run, _NODE, [0.0] + [1.0] * 24)
    from dpc_radar.archive import path as frame_path
    from rasterio.io import MemoryFile

    for t in _blocks(T0):
        p = frame_path(radar, "CUM3", t)
        p.parent.mkdir(parents=True, exist_ok=True)
        with MemoryFile() as mem:
            with mem.open(
                driver="GTiff",
                height=200,
                width=200,
                count=1,
                dtype="float32",
                crs="EPSG:4326",
                transform=_TRANSFORM,
            ) as ds:
                ds.write(np.full((1, 200, 200), 3.0, dtype="float32"))
            p.write_bytes(mem.read())
    monkeypatch.setenv("OPENMETEO__RUN_ARCHIVE_DIR", str(archive))
    monkeypatch.setenv("RADAR_ARCHIVE__CARTELLA", str(radar))
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_FORECASTS", "archive")
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_REFERENCE", "merging")
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_START", T0.date().isoformat())
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_END", T0.date().isoformat())
    monkeypatch.setenv("LIMEN_REPORTS_DIR", str(tmp_path / "out"))
    from limen.config.settings import get_settings

    get_settings.cache_clear()
    try:
        code = await cli.run(now=T0 + timedelta(days=2))
    finally:
        get_settings.cache_clear()
    assert code == 0
    doc = json.loads(next((tmp_path / "out").glob("*.metriche.json")).read_text())
    row = doc["skill"][0]
    assert (row["reference"], row["model"], row["lead_hours"], row["n"]) == (
        "merging",
        "ecmwf_ifs025",
        24,
        1,
    )
    assert row["bias_mm"] == pytest.approx(0.0)  # 24 mm previsti, 8 x 3 mm caduti
    assert doc["api_calls"] == 0
    assert next((tmp_path / "out").glob("weather_skill_*.md")).exists()


async def test_comando_rifiuta_variabili_fuori_valori(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_CONFIG", "")
    monkeypatch.setenv("LIMEN_WEATHER_SKILL_REFERENCE", "satellite")
    assert await cli.run(now=T0) == 2


# ---------------------------------------------------------------------------
# Corse passate: lotti da cento, quota
# ---------------------------------------------------------------------------
_PR_URL = "https://previous-runs.test/v1/forecast"


def _point(models: tuple[str, ...], value: float) -> dict[str, object]:
    times = [(T0 - timedelta(hours=23 - k)).strftime("%Y-%m-%dT%H:%M") for k in range(24)]
    hourly: dict[str, object] = {"time": times}
    for m in models:
        hourly[f"precipitation_{m}"] = [value] * 24
        hourly[f"precipitation_previous_day1_{m}"] = [None] * 24
    return {"hourly": hourly}


async def test_corse_passate_a_lotti_e_429(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx
    import respx

    from limen.integrations._http import SharedHttpClient
    from limen.integrations.openmeteo import previous_runs as pr

    monkeypatch.setattr(pr, "previous_runs_url", lambda: _PR_URL)
    models = ("ecmwf_ifs025", "gfs_seamless")
    nodes = [(6.0 + 0.25 * k, 40.0) for k in range(150)]
    sizes: list[int] = []

    def answer(request: httpx.Request) -> httpx.Response:
        n = len(request.url.params["latitude"].split(","))
        sizes.append(n)
        return httpx.Response(200, json=[_point(models, 0.5) for _ in range(n)])

    await SharedHttpClient.aclose()
    try:
        with respx.mock() as mock:
            mock.get(_PR_URL).mock(side_effect=answer)
            got = await pr.hourly_by_lead(
                nodes, start=T0.date(), end=T0.date(), models=models, leads=(24, 48)
            )
        assert sizes == [100, 50] and got.calls == 2 and not got.quota_exhausted
        assert len(got.series[("gfs_seamless", 24)]) == 150
        hourly = got.series[("ecmwf_ifs025", 24)][nodes[0]]
        assert ws.window_sum(hourly, cli.window_hours(T0)) == pytest.approx(12.0)
        # una serie tutta null resta None, non zero
        day1 = got.series[("ecmwf_ifs025", 48)][nodes[0]]
        assert set(day1.values()) == {None}
        assert ws.window_sum(day1, cli.window_hours(T0)) is None

        calls: list[int] = []

        def first_then_quota(_request: httpx.Request) -> httpx.Response:
            calls.append(1)
            if len(calls) == 1:
                return httpx.Response(200, json=[_point(models, 1.0) for _ in range(100)])
            return httpx.Response(429, json={"reason": "limit"})  # anche dopo i tentativi

        with respx.mock() as mock:
            mock.get(_PR_URL).mock(side_effect=first_then_quota)
            got = await pr.hourly_by_lead(
                nodes, start=T0.date(), end=T0.date(), models=models, leads=(24,)
            )
        assert got.quota_exhausted
        assert len(got.series[("ecmwf_ifs025", 24)]) == 100  # quelli già letti restano
    finally:
        await SharedHttpClient.aclose()


async def test_corse_passate_non_sovrascrivono_l_archivio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.integrations.openmeteo.previous_runs import HourlyByLead

    hourly: dict[datetime, float | None] = dict.fromkeys(cli.window_hours(T0), 1.0)

    async def fake(*_a: object, **_k: object) -> HourlyByLead:
        return HourlyByLead(series={("ecmwf_ifs025", 24): {_NODE: hourly}}, calls=1)

    monkeypatch.setattr(cli, "hourly_by_lead", fake)
    f = cli.Forecasts()
    f.values[("ecmwf_ifs025", 24, _NODE, T0)] = (3.0, "archive")
    await cli.from_previous_runs([_NODE, (13.0, 41.0)], ("ecmwf_ifs025",), (24,), [T0], 100, f)
    assert f.values[("ecmwf_ifs025", 24, _NODE, T0)] == (3.0, "archive")
    assert f.api_calls == 1
