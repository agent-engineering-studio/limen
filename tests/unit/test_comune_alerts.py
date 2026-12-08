from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from limen.core import comune_alerts as ca
from limen.core.alert_rule_search import apply_rule, normalize
from limen.core.models.hazard import HazardType

ROMA = ZoneInfo("Europe/Rome")
D = date(2026, 1, 10)


def _hours(day: date, values: list[float | None]) -> dict[datetime, float | None]:
    t0 = datetime(day.year, day.month, day.day, 0, tzinfo=ROMA)
    return {(t0 + timedelta(hours=i)).astimezone(UTC): v for i, v in enumerate(values)}


def _params(**kw: object) -> ca.AlertRuleParams:
    base: dict[str, object] = {"aggregation": "day", "window_days": 1, "decay": 0.5, "cutoff": 0.4}
    return ca.AlertRuleParams.model_validate({**base, **kw})


def test_unmeasured_comune_is_none_not_false() -> None:
    serie = ca.comune_day_values({"A": _hours(D, [None] * 24)}, ROMA)
    assert serie["A"][D] is None
    assert ca.comune_alert_states(serie, _params(), D) == {"A": None}


def test_partially_measured_day_uses_measured_hours() -> None:
    serie = ca.comune_day_values({"A": _hours(D, [None, 0.1, math.nan, 0.6])}, ROMA)
    assert serie["A"][D] == 0.6
    assert ca.comune_alert_states(serie, _params(), D) == {"A": True}


def test_day_is_the_italian_day() -> None:
    h = _hours(D, [0.1] * 24)
    h[datetime(2026, 1, 9, 23, 30, tzinfo=UTC)] = 0.9  # 00:30 del 10 a Roma
    assert ca.comune_day_values({"A": h}, ROMA)["A"][D] == 0.9


@pytest.mark.parametrize("agg", ["max", "mean", "ewma"])
def test_state_matches_apply_rule(agg: str) -> None:
    p = _params(aggregation=agg, window_days=2, decay=0.6)
    serie = {
        "A": {D - timedelta(days=1): 0.7, D: 0.2},
        "B": {D - timedelta(days=1): 0.1, D: 0.3},
    }
    atteso = apply_rule(serie, normalize(p.model_dump(exclude={"cutoff"})))
    stati = ca.comune_alert_states(serie, p, D)
    for c in serie:
        v = atteso[c][D]
        assert v is not None
        assert stati[c] == (v >= p.cutoff)


def test_base_rule_from_yaml_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert ca.base_rule(HazardType.LANDSLIDE).cutoff == 0.35
    assert ca.base_rule(HazardType.FLOOD).cutoff == 0.25
    assert ca.base_rule(HazardType.WILDFIRE).cutoff == 0.24
    testo = (
        (Path(ca.__file__).parent.parent / "config" / "alert_rule.yaml")
        .read_text("utf-8")
        .replace("cutoff: 0.35", "cutoff: 0.5")
    )
    f = tmp_path / "alert_rule.yaml"
    f.write_text(testo, "utf-8")
    ca._base_rules.cache_clear()
    monkeypatch.setattr(
        ca.resources,
        "files",
        lambda _p: tmp_path,  # type: ignore[arg-type]
    )
    try:
        assert ca.base_rule(HazardType.LANDSLIDE).cutoff == 0.5
    finally:
        monkeypatch.undo()
        ca._base_rules.cache_clear()
