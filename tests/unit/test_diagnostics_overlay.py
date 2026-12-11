"""Le misure diagnostiche leggono la verità attraverso ``event_corrections`` (#866).

Shadow report, ``limen verify``, ``limen measure-graph``, la suscettibilità
sugli eventi e le misure di innesco leggono ``landslide_events`` con
``overlaid``; il report delle verifiche, l'osservatorio e il laboratorio
leggono ``verifiche_eventi`` con ``corrected``. Senza correzioni query,
argomenti e righe sono quelli di prima; con un doppione, una data o un
comune corretti i conti cambiano."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import Any

import pytest

from limen.cli.verifiche_report import riepiloga
from limen.core.catalogo_verita import Segnalazione, configurazione
from limen.core.event_corrections import (
    CellPlace,
    Correction,
    EventCell,
    as_field,
    overlay_event_cells,
    report_overlays,
)
from limen.core.models.hazard import HazardType
from limen.data.repos import misure_repo
from limen.data.repos import verifiche_eventi_repo as vr
from limen.data.repos.catalogo_verita_repo import LandslideOverlay, overlaid, substitutes
from limen.data.repos.verifiche_eventi_repo import RigaTerritorio, RigaVerifica
from limen.ml import shadow

_CFG = configurazione()
_L = HazardType.LANDSLIDE
_D3 = datetime(2026, 10, 3, 12, tzinfo=UTC)
_D5 = datetime(2026, 10, 5, 12, tzinfo=UTC)
_FUORI = datetime(2026, 11, 20, 12, tzinfo=UTC)


def _rep(chiave: str, quando: datetime, istat: str) -> Segnalazione:
    return Segnalazione(_L, "IR", chiave, quando, istat, "it-puglia", "T1", "P1")


_REPORTS = [_rep("ev-a", _D3, "001"), _rep("ev-b", _D5, "002"), _rep("ev-c", _D3, "003")]


def _c(
    event_id: str, field: str, value: Any, region: str | None = None, id_: int = 1
) -> Correction:
    return Correction(_L, event_id, as_field(field), value, region=region, id=id_)


def _overlay(
    corrections: list[Correction], relocated: dict[str, CellPlace] | None = None
) -> LandslideOverlay:
    by_report = report_overlays(_REPORTS, _CFG, corrections, _L)
    return LandslideOverlay(
        {k.split(":", 1)[1]: v for k, v in by_report.items()}, relocated or {}, "x" * 64
    )


_ALL = [
    _c("IR:ev-c", "duplicate_of", "IR:ev-a", id_=1),
    _c("IR:ev-b", "occurred_at", _FUORI, id_=2),
    _c("IR:ev-a", "istat_code", "009", region="it-basilicata", id_=3),
]
_MOVED = {"ev-a": CellPlace("c9", "it-basilicata", 16.1, 40.2)}


# --- landslide_events: la sottoquery corretta ------------------------------


def test_without_corrections_the_query_is_untouched() -> None:
    for sql in (shadow._TRUTH_SQL, misure_repo._FRANA):
        assert overlaid(sql, None, 4) == (sql, [])
        assert overlaid(sql, LandslideOverlay(), 4) == (sql, [])


def test_substitutes_follow_the_overlay() -> None:
    s = substitutes(_overlay(_ALL, _MOVED))
    # Tutte e tre le righe toccate escono dalla lettura grezza; il doppione
    # non rientra, la data corretta rientra al suo posto, il comune corretto
    # rientra sul centroide della cella nuova.
    assert s.excluded == ["ev-a", "ev-b", "ev-c"]
    assert s.ids == ["ev-a", "ev-b"]
    assert s.times == [None, _FUORI]
    assert (s.lons, s.lats) == ([16.1, None], [40.2, None])


def test_a_comune_without_cells_drops_the_event() -> None:
    s = substitutes(_overlay([_ALL[2]]))
    assert (s.excluded, s.ids) == (["ev-a"], [])


def test_substitutes_agree_with_overlay_event_cells() -> None:
    """Lo stesso risultato delle righe evento-cella del backtest."""
    overlay = _overlay(_ALL, _MOVED)
    rows = [
        EventCell("ev-a", "c1", "it-puglia", _D3),
        EventCell("ev-b", "c2", "it-puglia", _D5),
        EventCell("ev-c", "c3", "it-puglia", _D3),
    ]
    expected = {
        (r.event_id, r.cell_id, r.occurred_at)
        for r in overlay_event_cells(rows, overlay.overlays, overlay.relocated)
    }
    s = substitutes(overlay)
    kept = {(r.event_id, r.cell_id, r.occurred_at) for r in rows if r.event_id not in s.excluded}
    cell_of = {r.event_id: r.cell_id for r in rows}
    for i, t, lon in zip(s.ids, s.times, s.lons, strict=True):
        cell = overlay.relocated[i].cell_id if lon is not None else cell_of[i]
        kept.add((i, cell, t or next(r.occurred_at for r in rows if r.event_id == i)))
    assert kept == expected


def _placeholders(sql: str) -> set[int]:
    return {int(n) for n in re.findall(r"\$(\d+)", sql)}


@pytest.mark.parametrize(
    ("sql", "first"),
    [
        (shadow._TRUTH_SQL, 4),
        (shadow._EVENT_COUNT_SQL, 3),
        (shadow._RELIABILITY_PAIRS_SQL, 5),
        (misure_repo._FRANA, 4),
    ],
)
def test_overlaid_numbers_its_parameters_after_the_query(sql: str, first: int) -> None:
    out, extra = overlaid(sql, _overlay(_ALL, _MOVED), first)
    assert "FROM landslide_events e WHERE NOT" in out
    assert len(extra) == 5
    assert max(_placeholders(out)) == first + 4
    assert _placeholders(out) - _placeholders(sql) == set(range(first, first + 5))


class _Conn:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def fetch(self, sql: str, *args: object, **_kw: object) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        if "count(*) AS n" in sql:
            return [{"n": 0}]
        return []


async def test_shadow_reads_the_truth_through_the_overlay() -> None:
    since = datetime(2026, 9, 1, tzinfo=UTC)
    raw, fixed = _Conn(), _Conn()
    await shadow.collect_shadow_summary(raw, since=since, aoi_filter=None)
    await shadow.collect_shadow_summary(
        fixed, since=since, aoi_filter=None, overlay=_overlay(_ALL, _MOVED)
    )
    truth_raw = next(c for c in raw.calls if "MIN(e.event_time)" in c[0])
    truth_fixed = next(c for c in fixed.calls if "MIN(e.event_time)" in c[0])
    assert truth_raw == (shadow._TRUTH_SQL, (since, None, "landslide"))
    assert truth_fixed[1][3:] == (["ev-a", "ev-b", "ev-c"], ["ev-a", "ev-b"], [None, _FUORI],
                                   [16.1, None], [40.2, None])  # fmt: skip

    rel = _Conn()
    await shadow.collect_reliability(
        rel, since=since, aoi_filter=None, radius_m=500.0, overlay=_overlay(_ALL, _MOVED)
    )
    sql, args = rel.calls[0]
    assert "WHERE NOT (e.id = ANY($3::text[]))" in sql and len(args) == 7


async def test_measure_graph_truth_reads_the_overlay(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _Conn()

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_Conn]:
        yield conn

    monkeypatch.setattr(misure_repo, "acquire", _acquire)
    dal, al = date(2026, 10, 1), date(2026, 10, 31)
    await misure_repo.verita_aoi(_L, "it-puglia", dal=dal, al=al, copertura=0.0)
    await misure_repo.verita_aoi(
        _L, "it-puglia", dal=dal, al=al, copertura=0.0, overlay=_overlay(_ALL, _MOVED)
    )
    (sql_raw, args_raw), (sql_fixed, args_fixed) = conn.calls
    assert args_raw == (dal, al, "it-puglia") and "WHERE NOT" not in sql_raw
    assert args_fixed[:3] == args_raw and args_fixed[3] == ["ev-a", "ev-b", "ev-c"]
    assert "$8::float8[]" in sql_fixed


# --- verifiche_eventi: le righe del registro --------------------------------


_T = datetime(2026, 10, 10, 10, tzinfo=UTC)
_DAL = datetime(2026, 10, 1, tzinfo=UTC)
_AL = datetime(2026, 10, 31, tzinfo=UTC)


def _riga(
    slug: str,
    *,
    hazard: HazardType = _L,
    esito: str = "anticipata",
    comuni: tuple[str, ...] = ("001",),
    quando: datetime = _T,
) -> RigaVerifica:
    return RigaVerifica(
        slug=slug,
        hazard=hazard,
        esito=esito,
        evento_at=quando,
        luogo=slug,
        anticipo_ore_moderato=30,
        anticipo_ore_alto=None,
        classe_prevista_max="Moderate",
        fondo_classe_max="Low",
        fondo_giorni_moderato=None,
        anticipo_sopra_fondo_ore=30,
        comuni=comuni,
        precisione_ora="T1",
    )


_RIGHE = [
    _riga("frana-a", comuni=("001",)),
    _riga("frana-b", comuni=("002",)),
    _riga("frana-c", comuni=("003",), esito="mancata"),
    _riga("alluvione-x", hazard=HazardType.FLOOD, comuni=("004", "005")),
]


def _vc(hazard: HazardType, event_id: str, field: str, value: Any, **kw: Any) -> Correction:
    return Correction(hazard, event_id, as_field(field), value, **kw)


def _summary(righe: list[RigaVerifica]) -> dict[HazardType, tuple[int, int, int]]:
    return {s.hazard: (s.verificati, s.non_verificabili, s.anticipate) for s in riepiloga(righe)}


def test_verifications_without_corrections_are_unchanged() -> None:
    assert vr.overlays_of(_RIGHE, []) == {}
    assert vr.corrected(_RIGHE, {}, dal=_DAL, al=_AL) == _RIGHE


def test_a_duplicate_verification_counts_once() -> None:
    corr = [_vc(_L, "stampa:stampa:frana-b", "duplicate_of", "stampa:stampa:frana-a", id=1)]
    out = vr.corrected(_RIGHE, vr.overlays_of(_RIGHE, corr), dal=_DAL, al=_AL)
    assert [r.slug for r in out] == ["frana-a", "frana-c", "alluvione-x"]
    assert _summary(_RIGHE)[_L] == (3, 0, 2)
    assert _summary(out)[_L] == (2, 0, 1)


def test_a_date_correction_moves_the_verification_out_of_the_window() -> None:
    corr = [_vc(_L, "stampa:stampa:frana-a", "occurred_at", _FUORI, id=1)]
    out = vr.corrected(_RIGHE, vr.overlays_of(_RIGHE, corr), dal=_DAL, al=_AL)
    assert "frana-a" not in [r.slug for r in out]
    assert _summary(out)[_L] == (2, 0, 1)


def test_a_date_correction_can_bring_a_verification_in() -> None:
    fuori = [*_RIGHE, _riga("frana-d", comuni=("006",), quando=_FUORI)]
    corr = [_vc(_L, "stampa:stampa:frana-d", "occurred_at", _T, id=1)]
    out = vr.corrected(fuori, vr.overlays_of(fuori, corr), dal=_DAL, al=_AL)
    (d,) = [r for r in out if r.slug == "frana-d"]
    # La misura congelata guardava novembre: dentro, ma non contata.
    assert (d.evento_at, d.esito, d.anticipo_ore_moderato) == (_T, "non_verificabile", None)
    assert _summary(out)[_L] == (3, 1, 2)


def test_a_comune_correction_leaves_the_frozen_measure_out() -> None:
    corr = [
        _vc(_L, "stampa:stampa:frana-a", "istat_code", "099", region="it-basilicata", id=1),
        _vc(HazardType.FLOOD, "cronaca:alluvione-x:005", "istat_code", "007", region="x", id=2),
    ]
    out = vr.corrected(_RIGHE, vr.overlays_of(_RIGHE, corr), dal=_DAL, al=_AL)
    by_slug = {r.slug: r for r in out}
    assert by_slug["frana-a"].comuni == ("099",)
    assert by_slug["frana-a"].esito == "non_verificabile"
    assert by_slug["alluvione-x"].comuni == ("004", "007")
    assert _summary(out) == {_L: (2, 1, 1), HazardType.FLOOD: (0, 1, 0)}


def test_territory_rows_use_the_same_corrections() -> None:
    righe = [
        RigaTerritorio("it-puglia", _T, "anticipata", "Low", 20, slug=r.slug, comuni=r.comuni)
        for r in _RIGHE[:3]
    ]
    corr = [_vc(_L, "stampa:stampa:frana-b", "duplicate_of", "stampa:stampa:frana-a", id=1)]
    assert [r.slug for r in vr.corrected(righe, vr.overlays_of(righe, corr))] == [
        "frana-a",
        "frana-c",
    ]
    moved = [_vc(_L, "stampa:stampa:frana-c", "occurred_at", _D3, id=1)]
    out = vr.corrected(righe, vr.overlays_of(righe, moved))
    assert [r.slug for r in out] == ["frana-c", "frana-a", "frana-b"]
    assert out[0] == replace(
        righe[2], evento_at=_D3, esito="non_verificabile", anticipo_sopra_fondo_ore=None,
        fondo_classe_max=None,
    )  # fmt: skip


async def test_elenca_corrette_without_corrections_is_elenca(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[datetime | None, datetime | None]] = []

    async def _elenca(*, dal: datetime | None = None, al: datetime | None = None) -> list[Any]:
        seen.append((dal, al))
        return list(_RIGHE)

    async def _none() -> list[Correction]:
        return []

    monkeypatch.setattr(vr, "elenca", _elenca)
    monkeypatch.setattr(vr, "_corrections", _none)
    assert await vr.elenca_corrette(dal=_DAL, al=_AL) == _RIGHE
    assert seen == [(_DAL, _AL)]

    async def _some() -> list[Correction]:
        return [_vc(_L, "stampa:stampa:frana-b", "duplicate_of", "stampa:stampa:frana-a", id=1)]

    monkeypatch.setattr(vr, "_corrections", _some)
    out = await vr.elenca_corrette(dal=_DAL, al=_AL)
    # Con correzioni si legge tutto il registro: la finestra vale sulla data corretta.
    assert seen[-1] == (None, None)
    assert [r.slug for r in out] == ["frana-a", "frana-c", "alluvione-x"]


# --- verifiche_eventi nelle query: failure report e radar -------------------

_DUP = _vc(_L, "stampa:stampa:frana-b", "duplicate_of", "stampa:stampa:frana-a", id=1)
_DATA = _vc(_L, "stampa:stampa:frana-c", "occurred_at", _D3, id=2)
_COMUNE = _vc(HazardType.FLOOD, "cronaca:alluvione-x:005", "istat_code", "007", region="x", id=3)


def test_verification_substitutes_follow_the_overlay() -> None:
    s = vr.substitutes_of(_RIGHE, vr.overlays_of(_RIGHE, [_DUP, _DATA, _COMUNE]))
    # Il doppione esce e non rientra; la data e i comuni corretti rientrano.
    assert s.excluded == ["frana-b", "frana-c", "alluvione-x"]
    assert s.slugs == ["frana-c", "alluvione-x"]
    assert s.hazards == ["landslide", "flood"]
    assert s.times == [_D3, _T]
    assert s.comuni == ["003", "004,007"]


def _verification_queries() -> list[str]:
    from limen.cli import misura_radar_adozione as adozione
    from limen.data.repos import failure_intelligence_repo as fi

    return [fi._SQL_ALLERTE, adozione._SQL_CATALOGO]


def test_verifications_in_sql_untouched_without_corrections() -> None:
    empty = vr.VerificationSubstitutes([], [], [], [], [])
    for sql in _verification_queries():
        assert vr.overlaid_verifications(sql, None, 3) == (sql, [])
        assert vr.overlaid_verifications(sql, empty, 3) == (sql, [])


@pytest.mark.parametrize("first", [3, 8])
def test_overlaid_verifications_replaces_the_table_once(first: int) -> None:
    subs = vr.substitutes_of(_RIGHE, vr.overlays_of(_RIGHE, [_DUP, _DATA]))
    for sql in _verification_queries():
        out, extra = vr.overlaid_verifications(sql, subs, first)
        assert out.count("FROM verifiche_eventi t WHERE t.slug <> ALL") == 1
        assert len(extra) == 5 and extra[0] == ["frana-b", "frana-c"]
        assert _placeholders(out) - _placeholders(sql) == set(range(first, first + 5))


async def test_alerts_without_event_read_verifications_through_corrections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from limen.data.repos import failure_intelligence_repo as fi

    calls: list[tuple[str, tuple[object, ...]]] = []

    class _C:
        async def fetch(self, sql: str, *args: object, **_kw: object) -> list[Any]:
            calls.append((sql, args))
            return []

        def transaction(self, **_kw: object) -> Any:
            @asynccontextmanager
            async def _t() -> AsyncIterator[None]:
                yield

            return _t()

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_C]:
        yield _C()

    subs: list[vr.VerificationSubstitutes | None] = [None]

    async def _subs() -> vr.VerificationSubstitutes | None:
        return subs[0]

    async def _no_landslides() -> LandslideOverlay:
        return LandslideOverlay()

    monkeypatch.setattr(fi, "acquire", _acquire)
    monkeypatch.setattr(fi, "landslide_overlay", _no_landslides)
    monkeypatch.setattr(vr, "verification_substitutes", _subs)
    await fi.alerts_without_event(dal=_DAL, al=_AL)
    assert calls[-1] == (fi._SQL_ALLERTE, (_DAL, _AL))

    subs[0] = vr.substitutes_of(_RIGHE, vr.overlays_of(_RIGHE, [_DUP]))
    await fi.alerts_without_event(dal=_DAL, al=_AL)
    sql, args = calls[-1]
    assert "t.slug <> ALL($3::text[])" in sql
    assert args[2:] == (["frana-b"], [], [], [], [])


def _event(slug: str, *, comuni: tuple[str, ...], quando: datetime = _T) -> Any:
    from limen.data.repos.failure_intelligence_repo import EventRow

    return EventRow(
        slug=slug,
        hazard=_L,
        esito="mancata",
        evento_at=quando,
        luogo=slug,
        comuni=comuni,
        precisione_ora="T1",
        precisione_luogo="P1",
        misura={"fondo_classe_max": "Low", "corse": []},
        lon=16.0,
        lat=40.0,
        aoi_id="it-puglia",
    )


_EVENTI = [
    _event("frana-a", comuni=("001",)),
    _event("frana-b", comuni=("002",)),
    _event("frana-c", comuni=("003",)),
]


@pytest.fixture
def failure_rows(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    from limen.data.repos import failure_intelligence_repo as fi

    state: dict[str, Any] = {"seen": [], "corrections": [], "moved": []}

    async def _rows(*, dal: datetime | None, al: datetime | None) -> list[Any]:
        state["seen"].append((dal, al))
        return [e for e in _EVENTI if (dal is None or e.evento_at >= dal)]

    async def _load() -> list[Correction]:
        return list(state["corrections"])

    async def _relocate(moves: dict[str, str]) -> dict[str, vr.RelocatedPoint]:
        state["moved"].append(moves)
        return {s: vr.RelocatedPoint(15.5, 41.5, "it-basilicata") for s in moves}

    monkeypatch.setattr(fi, "_verified_events", _rows)
    monkeypatch.setattr(vr, "load_corrections", _load)
    monkeypatch.setattr(vr, "relocate", _relocate)
    return state


async def test_failure_events_without_corrections_are_unchanged(
    failure_rows: dict[str, Any],
) -> None:
    from limen.data.repos import failure_intelligence_repo as fi

    assert await fi.verified_events(dal=_DAL, al=_AL) == _EVENTI
    assert failure_rows["seen"] == [(_DAL, _AL)] and failure_rows["moved"] == []


async def test_a_corrected_event_is_not_diagnosed_from_its_old_measure(
    failure_rows: dict[str, Any],
) -> None:
    from limen.core.event_atlas import diagnose_rows
    from limen.core.failure_intelligence import Cause, DiagnosisParams
    from limen.core.scoring.regional_thresholds import load_hazard_thresholds
    from limen.data.repos import failure_intelligence_repo as fi

    failure_rows["corrections"] = [
        _DUP,
        _vc(_L, "stampa:stampa:frana-c", "istat_code", "099", region="it-basilicata", id=2),
    ]
    out = await fi.verified_events(dal=_DAL, al=_AL)
    assert failure_rows["seen"][-1] == (None, None)
    # Il doppione esce; il comune corretto porta il punto nel comune nuovo.
    assert [e.slug for e in out] == ["frana-a", "frana-c"]
    c = out[1]
    assert (c.corrected, c.esito, c.misura, c.comuni) == (True, "non_verificabile", {}, ("099",))
    assert (c.lon, c.lat, c.aoi_id) == (15.5, 41.5, "it-basilicata")
    assert failure_rows["moved"] == [{"frana-c": "099"}]

    thresholds = {h: load_hazard_thresholds(h) for h in HazardType}
    raw, _ = diagnose_rows(_EVENTI[2:], {}, [], thresholds, DiagnosisParams())
    fixed, _ = diagnose_rows(out[1:], {}, [], thresholds, DiagnosisParams())
    assert raw[0].kind == "missed" and raw[0].cause is not Cause.CORRECTED_NOT_REMEASURED
    assert (fixed[0].kind, fixed[0].cause) == ("not_verifiable", Cause.CORRECTED_NOT_REMEASURED)


async def test_a_date_correction_moves_the_failure_window(failure_rows: dict[str, Any]) -> None:
    from limen.data.repos import failure_intelligence_repo as fi

    failure_rows["corrections"] = [_vc(_L, "stampa:stampa:frana-a", "occurred_at", _FUORI, id=1)]
    out = await fi.verified_events(dal=_DAL, al=_AL)
    assert [e.slug for e in out] == ["frana-b", "frana-c"]
    later = await fi.verified_events(dal=_AL, al=None)
    # Solo la data: il punto resta quello registrato, nessun comune da cercare.
    assert [(e.slug, e.corrected, e.lon) for e in later] == [("frana-a", True, 16.0)]
    assert failure_rows["moved"] == [{}, {}]


class _RadarConn:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.args: list[tuple[object, ...]] = []

    async def fetch(self, _sql: str, *args: Any) -> list[dict[str, Any]]:
        self.args.append(args)
        dal, al = args
        return [
            r
            for r in self.rows
            if (dal is None or r["evento_at"] >= dal) and (al is None or r["evento_at"] < al)
        ]


def _radar_row(slug: str, comuni: list[str], hazard: str = "landslide") -> dict[str, Any]:
    return {
        "slug": slug,
        "hazard": hazard,
        "evento_at": _T,
        "precisione_ora": "T1",
        "comuni": comuni,
        "lon": 16.0,
        "lat": 40.0,
    }


async def test_radar_events_through_corrections(monkeypatch: pytest.MonkeyPatch) -> None:
    from limen.cli import misura_radar_adozione as adozione

    conn = _RadarConn(
        [
            _radar_row("frana-a", ["001"]),
            _radar_row("frana-b", ["002"]),
            _radar_row("frana-c", ["003"]),
            _radar_row("alluvione-x", ["004", "005"], "flood"),
        ]
    )
    corrections: list[Correction] = []

    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_RadarConn]:
        yield conn

    async def _load() -> list[Correction]:
        return corrections

    async def _relocate(moves: dict[str, str]) -> dict[str, vr.RelocatedPoint]:
        return {s: vr.RelocatedPoint(15.3, 41.0, None) for s in moves}

    monkeypatch.setattr(adozione, "acquire", _acquire)
    monkeypatch.setattr(vr, "load_corrections", _load)
    monkeypatch.setattr(vr, "relocate", _relocate)
    dal, al = date(2026, 10, 1), date(2026, 10, 30)

    raw = await adozione._verificati(dal, al)
    assert [e.slug for e in raw] == ["frana-a", "frana-b", "frana-c", "alluvione-x"]
    assert conn.args[-1] == (_DAL, datetime(2026, 10, 31, tzinfo=UTC))

    corrections[:] = [
        _DUP,
        _vc(_L, "stampa:stampa:frana-a", "istat_code", "099", region="it-basilicata", id=4),
        _vc(_L, "stampa:stampa:frana-c", "occurred_at", _FUORI, id=2),
        _COMUNE,
    ]
    out = await adozione._verificati(dal, al)
    assert conn.args[-1] == (None, None)
    # Il doppione esce, la data corretta porta fuori dalla finestra, il comune
    # corretto sposta il punto; l'alluvione ha cambiato il secondo comune, non il
    # primo, e il suo punto resta.
    assert [(e.slug, e.lon) for e in out] == [("frana-a", 15.3), ("alluvione-x", 16.0)]

    later = await adozione._verificati(date(2026, 11, 1), date(2026, 11, 30))
    assert [(e.slug, e.at) for e in later] == [("frana-c", _FUORI)]


def test_a_query_without_alias_is_refused_not_left_raw() -> None:
    subs = vr.substitutes_of(_RIGHE, vr.overlays_of(_RIGHE, [_DUP]))
    with pytest.raises(ValueError, match="senza alias"):
        vr.overlaid_verifications("SELECT slug FROM verifiche_eventi WHERE true", subs, 1)
