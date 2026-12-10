"""``limen backtest`` e le etichette del feature store leggono le frane
attraverso ``event_corrections`` (#866).

Senza correzioni il risultato è quello di prima; una correzione di data,
comune o doppione cambia colti e mancati del backtest e le etichette."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shapely.geometry import Point

from limen.cli import backtest as bt
from limen.core.catalogo_verita import Segnalazione, configurazione
from limen.core.event_corrections import (
    CellPlace,
    Correction,
    EventCell,
    ReportOverlay,
    as_field,
    corrected_events,
    overlay_event_cells,
    report_overlays,
)
from limen.core.models.hazard import HazardType
from limen.data.repos.catalogo_verita_repo import LandslideOverlay
from limen.ml import feature_store as fs

_CFG = configurazione()
_L = HazardType.LANDSLIDE
_START = datetime(2026, 10, 1, tzinfo=UTC)
_END = datetime(2026, 10, 10, tzinfo=UTC)
_D3 = datetime(2026, 10, 3, 12, tzinfo=UTC)
_D5 = datetime(2026, 10, 5, 12, tzinfo=UTC)
_D7 = datetime(2026, 10, 7, 12, tzinfo=UTC)
_FUORI = datetime(2026, 11, 20, 12, tzinfo=UTC)


def _rep(chiave: str, quando: datetime, istat: str, fonte: str = "IR") -> Segnalazione:
    return Segnalazione(_L, fonte, chiave, quando, istat, "it-puglia", "T1", "P1")


# Le frane delle fonti come le vede il catalogo: comuni diversi, niente doppioni automatici.
_REPORTS = [
    _rep("ev-a", _D3, "001"),
    _rep("ev-b", _D5, "002"),
    _rep("ev-c", _D3, "003"),
    _rep("ev-fuori", _FUORI, "004"),
]

# Le stesse frane nelle loro celle; ev-c sta su due celle (punto sul bordo).
_ROWS = [
    EventCell("ev-a", "c1", "it-puglia", _D3, "T1"),
    EventCell("ev-b", "c2", "it-puglia", _D5, "T3"),
    EventCell("ev-c", "c3", "it-puglia", _D3, None),
    EventCell("ev-c", "c4", "it-puglia", _D3, None),
    EventCell("ev-fuori", "c5", "it-puglia", _FUORI, "T1"),
    EventCell("ev-altra", "c9", "it-basilicata", _D3, "T1"),
]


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


def _truth(overlay: LandslideOverlay) -> tuple[dict[str, datetime], set[str]]:
    rows = overlay_event_cells(_ROWS, overlay.overlays, overlay.relocated)
    return bt.truth_from_event_cells(rows, "it-puglia", start=_START, end=_END)


# --- il livello puro --------------------------------------------------------


def test_no_corrections_no_overlay() -> None:
    assert report_overlays(_REPORTS, _CFG, [], _L) == {}
    indep = _c("IR:ev-a", "independent", False)
    assert report_overlays(_REPORTS, _CFG, [indep], _L) == {}
    flood = Correction(HazardType.FLOOD, "IR:ev-a", "occurred_at", _D7, id=2)
    assert report_overlays(_REPORTS, _CFG, [flood], _L) == {}


def test_overlay_fields() -> None:
    got = report_overlays(
        _REPORTS,
        _CFG,
        [
            _c("IR:ev-a", "occurred_at", _D7, id_=1),
            _c("IR:ev-b", "duplicate_of", "IR:ev-c", id_=2),
            _c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=3),
            # Un comune che non c'è (regione None) è orfano: niente effetto.
            _c("IR:ev-fuori", "istat_code", "999", region=None, id_=4),
        ],
        _L,
    )
    assert got == {
        "IR:ev-a": ReportOverlay(occurred_at=_D7),
        "IR:ev-b": ReportOverlay(merged=True),
        "IR:ev-c": ReportOverlay(istat="005", region="it-puglia"),
    }


def test_overlay_agrees_with_catalogue() -> None:
    corrections = [
        _c("IR:ev-a", "occurred_at", _D7, id_=1),
        _c("IR:ev-b", "duplicate_of", "IR:ev-c", id_=2),
        _c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=3),
    ]
    events, _ = corrected_events(_REPORTS, _REPORTS, _CFG, corrections)
    by_key = {e.chiave: e for e in events}
    assert "ev-b" not in by_key
    assert by_key["ev-a"].quando == _D7
    assert by_key["ev-c"].istat == "005"


def test_duplicate_cycle_and_self_are_ignored() -> None:
    cycle = [
        _c("IR:ev-a", "duplicate_of", "IR:ev-b", id_=1),
        _c("IR:ev-b", "duplicate_of", "IR:ev-a", id_=2),
    ]
    assert report_overlays(_REPORTS, _CFG, cycle, _L) == {}
    missing = [_c("IR:ev-a", "duplicate_of", "IR:nessuno", id_=1)]
    assert report_overlays(_REPORTS, _CFG, missing, _L) == {}


def test_revert_restores() -> None:
    corrections = [
        _c("IR:ev-b", "duplicate_of", "IR:ev-c", id_=1),
        _c("IR:ev-b", "duplicate_of", None, id_=2),
    ]
    assert report_overlays(_REPORTS, _CFG, corrections, _L) == {}


# --- la verità del backtest ------------------------------------------------


def test_identity_without_corrections() -> None:
    """Senza correzioni l'aggregazione è quella della query di sempre."""
    truth, senza_ora = _truth(LandslideOverlay())
    assert truth == {"c1": _D3, "c2": _D5, "c3": _D3, "c4": _D3}
    assert senza_ora == {"c2", "c3", "c4"}


def test_first_event_per_cell_is_the_anchor() -> None:
    rows = [
        EventCell("z", "c1", "it-puglia", _D5, "T1"),
        EventCell("y", "c1", "it-puglia", _D3, "T3"),
        EventCell("x", "c1", "it-puglia", _D3, "T1"),
    ]
    truth, senza_ora = bt.truth_from_event_cells(rows, "it-puglia", start=_START, end=_END)
    assert truth == {"c1": _D3}
    assert senza_ora == set()


def test_date_correction_moves_event_in_and_out_of_window() -> None:
    out = _overlay([_c("IR:ev-a", "occurred_at", _FUORI, id_=1)])
    inside = _overlay([_c("IR:ev-fuori", "occurred_at", _D7, id_=1)])
    assert "c1" not in _truth(out)[0]
    assert _truth(inside)[0]["c5"] == _D7


def test_duplicate_leaves_truth() -> None:
    truth, _ = _truth(_overlay([_c("IR:ev-b", "duplicate_of", "IR:ev-a", id_=1)]))
    assert "c2" not in truth
    assert set(truth) == {"c1", "c3", "c4"}


def test_comune_correction_relocates_to_one_cell() -> None:
    reloc = {"ev-c": CellPlace("c7", "it-puglia", 16.0, 41.0)}
    truth, senza_ora = _truth(
        _overlay([_c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=1)], reloc)
    )
    assert "c3" not in truth and "c4" not in truth
    assert truth["c7"] == _D3
    assert "c7" in senza_ora


def test_comune_correction_without_cells_drops_event() -> None:
    truth, _ = _truth(_overlay([_c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=1)]))
    assert "c3" not in truth and "c4" not in truth


def test_comune_correction_into_other_aoi_leaves() -> None:
    reloc = {"ev-a": CellPlace("c9", "it-basilicata")}
    truth, _ = _truth(
        _overlay([_c("IR:ev-a", "istat_code", "005", region="it-basilicata", id_=1)], reloc)
    )
    assert "c1" not in truth


def test_corrections_change_hits_and_misses() -> None:
    """Allerte su c1 il 3/10 mattina e su c7: la data e il comune corretti
    trasformano mancati in colti, un doppione toglie un mancato."""
    alerts = {
        "c1": [_D3 - timedelta(hours=6)],
        "c2": [],
        "c3": [],
        "c4": [],
        "c7": [_D3 - timedelta(hours=3)],
    }

    def score(overlay: LandslideOverlay) -> tuple[int, int]:
        truth, _ = _truth(overlay)
        hits, misses, _ = bt._match_truth(
            {c: alerts.get(c, []) for c in truth}, truth, lead_max_hours=24
        )
        return hits, misses

    assert score(LandslideOverlay()) == (1, 3)
    # La frana b è un doppione di a: un mancato in meno.
    assert score(_overlay([_c("IR:ev-b", "duplicate_of", "IR:ev-a", id_=1)])) == (1, 2)
    # La frana a era del 7: l'allerta del 3 non la anticipa più.
    assert score(_overlay([_c("IR:ev-a", "occurred_at", _D7, id_=1)])) == (0, 4)
    # La frana c era nel comune 005, sulla cella c7 in allerta: colta.
    reloc = {"ev-c": CellPlace("c7", "it-puglia")}
    moved = _overlay([_c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=1)], reloc)
    assert score(moved) == (2, 1)


class _FakeConn:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        self.calls.append((sql, args))
        return self.rows


def _patch_acquire(monkeypatch: pytest.MonkeyPatch, module: Any, conn: _FakeConn) -> None:
    @asynccontextmanager
    async def _acquire() -> AsyncIterator[_FakeConn]:
        yield conn

    monkeypatch.setattr(module, "acquire", _acquire)


async def test_fetch_without_corrections_runs_the_old_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _FakeConn([{"cell_id": "c1", "first_event": _D3, "precisione_data": "T3"}])
    _patch_acquire(monkeypatch, bt, conn)
    got = await bt._fetch_truth_events(
        "it-puglia", start=_START, end=_END, overlay=LandslideOverlay()
    )
    assert got == ({"c1": _D3}, {"c1"})
    assert conn.calls == [(bt._TRUTH_SQL, ("it-puglia", _START, _END, None, None, None))]


async def test_fetch_with_corrections_reads_rows_and_applies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = _FakeConn(
        [
            {
                "event_id": r.event_id,
                "cell_id": r.cell_id,
                "aoi_id": r.aoi_id,
                "event_time": r.occurred_at,
                "temporal_accuracy": r.temporal_accuracy,
            }
            for r in _ROWS
        ]
    )
    _patch_acquire(monkeypatch, bt, conn)
    overlay = _overlay([_c("IR:ev-b", "duplicate_of", "IR:ev-a", id_=1)])
    truth, _ = await bt._fetch_truth_events("it-puglia", start=_START, end=_END, overlay=overlay)
    assert set(truth) == {"c1", "c3", "c4"}
    sql, args = conn.calls[0]
    assert sql == bt._TRUTH_ROWS_SQL
    assert args[-1] == ["ev-b"]


def test_report_names_the_corrections() -> None:
    text = bt.descrivi_correzioni(_overlay([_c("IR:ev-a", "occurred_at", _D7, id_=1)]))
    assert "1 righe di frana corrette" in text
    assert "x" * 12 in text


# --- le etichette del feature store -----------------------------------------


def _positives() -> list[fs._PositiveEvent]:
    return [
        fs._PositiveEvent(
            iffi_id=r.event_id,
            cell_id=r.cell_id,
            aoi_id=r.aoi_id,
            occurrence_date=r.occurred_at,
            centroid_lonlat=(15.0 + i, 40.0),
            geom=Point(15.0 + i, 40.0),
        )
        for i, r in enumerate(_ROWS)
    ]


def test_labels_identity_without_corrections() -> None:
    positives = _positives()
    assert fs.corrected_positives(positives, LandslideOverlay(), min_occurrence=_START) == positives


def test_labels_follow_corrections() -> None:
    reloc = {"ev-c": CellPlace("c7", "it-puglia", 16.5, 41.5)}
    overlay = _overlay(
        [
            _c("IR:ev-b", "duplicate_of", "IR:ev-a", id_=1),
            _c("IR:ev-c", "istat_code", "005", region="it-puglia", id_=2),
            _c("IR:ev-fuori", "occurred_at", datetime(2026, 9, 1, tzinfo=UTC), id_=3),
        ],
        reloc,
    )
    got = fs.corrected_positives(_positives(), overlay, min_occurrence=_START)
    assert [(p.iffi_id, p.cell_id) for p in got] == [
        ("ev-a", "c1"),
        ("ev-c", "c7"),
        ("ev-altra", "c9"),
    ]
    moved = got[1]
    assert moved.centroid_lonlat == (16.5, 41.5)
    assert moved.geom.equals(Point(16.5, 41.5))


async def test_overlay_reader_skips_reports_without_landslide_corrections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nessuna correzione di frana: niente lettura delle segnalazioni, overlay vuoto."""
    from limen.data.repos import catalogo_verita_repo as repo
    from limen.data.repos import event_corrections_repo

    class _Tx:
        async def __aenter__(self) -> None:
            return None

        async def __aexit__(self, *exc: object) -> None:
            return None

    class _Conn(_FakeConn):
        def transaction(self, *, readonly: bool) -> _Tx:
            assert readonly
            return _Tx()

    conn = _Conn([])
    _patch_acquire(monkeypatch, repo, conn)

    async def _load(_conn: object) -> tuple[list[Correction], list[int]]:
        flood = Correction(HazardType.FLOOD, "ems:a:001", as_field("occurred_at"), _D7, id=1)
        return [flood, _c("IR:ev-a", "independent", True, id_=2)], []

    monkeypatch.setattr(event_corrections_repo, "load", _load)
    got = await repo.landslide_overlay()
    assert got == LandslideOverlay()
    assert conn.calls == []
