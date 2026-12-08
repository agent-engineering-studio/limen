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
    ca._base_rules.cache_clear()
    monkeypatch.setattr(ca, "_text", lambda: testo)
    try:
        assert ca.base_rule(HazardType.LANDSLIDE).cutoff == 0.5
    finally:
        monkeypatch.undo()
        ca._base_rules.cache_clear()


def test_partial_day_is_max_of_present_hours() -> None:
    # Il giorno in corso: solo le prime tre ore, nessuna 23. Resta nel risultato.
    serie = ca.comune_day_values({"A": _hours(D, [0.1, 0.5, 0.2])}, ROMA)
    assert serie["A"] == {D: 0.5}


def test_ewma_restarts_after_gap() -> None:
    p = _params(aggregation="ewma", decay=0.5, cutoff=0.5)
    d = [D - timedelta(days=k) for k in (3, 2, 1, 0)]
    # d[2] non misurato: lo stato riparte, il giorno dopo vale il suo valore grezzo.
    serie = {"A": {d[0]: 0.9, d[1]: 0.3, d[2]: None, d[3]: 0.4}}
    # Con il passato (0,9 -> 0,3 -> ...) l'ewma sarebbe 0,5*0,4+0,5*0,6 = 0,5: allerta.
    # Dopo il buco vale 0,4 < 0,5: nessuna allerta.
    assert ca.comune_alert_states(serie, p, d[3]) == {"A": False}
    assert ca.comune_alert_states(serie, p, d[2]) == {"A": None}
    assert ca.comune_alert_states(serie, p, d[1]) == {"A": True}  # 0,5*0,3+0,5*0,9 = 0,6


def test_ewma_restarts_after_missing_day() -> None:
    p = _params(aggregation="ewma", decay=0.5, cutoff=0.45)
    serie = {"A": {D - timedelta(days=2): 0.9, D: 0.5}}
    # Manca ieri: lo stato riparte, il valore è 0,5 (non 0,7).
    assert ca.comune_alert_states(serie, p, D) == {"A": True}
    p2 = _params(aggregation="ewma", decay=0.5, cutoff=0.6)
    assert ca.comune_alert_states(serie, p2, D) == {"A": False}


@pytest.mark.parametrize("giorno", [date(2026, 3, 29), date(2026, 10, 25)])
def test_dst_days_group_by_italian_day(giorno: date) -> None:
    # Ore UTC da mezzanotte locale a mezzanotte locale seguente (23 o 25 ore).
    inizio = datetime(giorno.year, giorno.month, giorno.day, tzinfo=ROMA).astimezone(UTC)
    fine = datetime(giorno.year, giorno.month, giorno.day, tzinfo=ROMA) + timedelta(days=1)
    fine_utc = fine.astimezone(UTC)
    n = int((fine_utc - inizio).total_seconds() // 3600)
    assert n in (23, 25)
    ore = {inizio + timedelta(hours=i): 0.1 for i in range(n)}
    ore[inizio + timedelta(hours=n // 2)] = 0.7
    ore[fine_utc] = 0.95  # prima ora del giorno dopo, locale
    serie = ca.comune_day_values({"A": ore}, ROMA)["A"]
    assert serie[giorno] == 0.7
    assert serie[giorno + timedelta(days=1)] == 0.95
    assert set(serie) == {giorno, giorno + timedelta(days=1)}


@pytest.mark.parametrize("hazard", list(HazardType))
def test_base_cutoff_is_the_moderate_lower_bound(hazard: HazardType) -> None:
    """M3: la soglia di base è il limite inferiore di Moderato del pericolo, letto dal suo YAML."""
    from limen.core.scoring.regional_thresholds import load_hazard_thresholds

    moderate = load_hazard_thresholds(hazard).classes.moderate.lo
    assert ca.base_rule(hazard).cutoff == pytest.approx(moderate)
