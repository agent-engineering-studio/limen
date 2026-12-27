"""I sei controlli che si ripetono (#1048), su righe scritte a mano."""

from __future__ import annotations

from datetime import date, timedelta

from limen.core import quality_checks as qc

D = date(2026, 12, 27)


def test_consistency_counts_unmeasured_apart() -> None:
    pairs = [(True, True), (True, False), (False, True), (False, False), (None, True)]
    (row,) = qc.forecast_consistency(qc.DayPair("flood", D, f, o) for f, o in pairs)
    assert row == {
        "hazard": "flood",
        "day": "2026-12-27",
        "both": 1,
        "only_forecast": 1,
        "only_day": 1,
        "neither": 1,
        "not_measured": 1,
    }


def test_a_signal_is_missed_without_an_event_nearby_in_time_and_hazard() -> None:
    rain = qc.Signal("rain", ("flood", "landslide"), "072006", "Bari", D, "80 mm")
    fire = qc.Signal("fire", ("wildfire",), "072006", "Bari", D, "12 ha")
    near = ("landslide", D - timedelta(days=1), ["072006"])
    assert qc.missed_events([rain, fire], [near]) == [fire]
    far = ("landslide", D - timedelta(days=2), ["072006"])
    assert set(qc.missed_events([rain, fire], [far])) == {rain, fire}


def test_rain_bias_uses_only_days_with_both() -> None:
    rows = [
        qc.RainPair("Puglia", 24, D, 10.0, 20.0),
        qc.RainPair("Puglia", 24, D, 0.0, 4.0),
        qc.RainPair("Puglia", 24, D, 50.0, None),
        qc.RainPair("Puglia", 48, D, None, 3.0),
    ]
    first, second = qc.rain_bias(rows)
    assert (first["comune_days"], first["not_measured"]) == (2, 1)
    assert (first["forecast_mm"], first["measured_mm"], first["difference_mm"]) == (5.0, 12.0, -7.0)
    assert second["difference_mm"] is None


def test_class_reliability_per_thousand() -> None:
    values = [(f"c{k}", D, 0.5 if k < 10 else None, True) for k in range(1000)]
    values += [("x", D, None, False)]
    got = qc.class_reliability(values, {("c0", D), ("c500", D)}, [("moderate", 0.3), ("high", 0.6)])
    by = {r["class"]: r for r in got}
    assert by["moderate"]["per_thousand"] == 100.0
    assert by["below_moderate"]["events"] == 1
    assert by["high"]["per_thousand"] is None
    assert by["not_measured"]["comune_days"] == 1


def test_constant_alerts_need_enough_measured_days() -> None:
    days = [D - timedelta(days=k) for k in range(28)]
    rows = [(c, d, True) for c in ("always", "event") for d in days]
    rows += [("once_calm", d, d != D) for d in days]
    rows += [("short", d, True if d != D else None) for d in days]
    assert qc.constant_alerts(rows, {"event"}, days=28) == (["always"], 3, 1)


def test_territory_age_never_says_up_to_date() -> None:
    got = qc.territory_age(
        [
            qc.Layer("iffi", "frane", "ISPRA", None, D - timedelta(days=3)),
            qc.Layer("dem", "quota", "CNR", None, None),
        ],
        D,
    )
    assert [r["id"] for r in got] == ["dem", "iffi"]
    assert got[0]["age_days"] is None and got[1]["age_days"] == 3
    assert all(r["newer_edition"] is None for r in got)
