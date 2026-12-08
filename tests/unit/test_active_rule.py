"""La regola in vigore: versione attiva sopra la base, e in ogni dubbio la base (#884)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
import structlog

from limen.core import active_rule as mod
from limen.core.comune_alerts import base_rule
from limen.core.models.hazard import HazardType
from limen.data.repos.lab_parameters_repo import ParameterVersion

H = HazardType.LANDSLIDE


def _version(params: dict[str, Any]) -> ParameterVersion:
    return ParameterVersion(
        id=7,
        hazard="landslide",
        kind="alert_rule",
        params=params,
        params_sha256="x",
        status="active",
        source_experiment_id=None,
        gate=None,
        previous_id=None,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        activated_at=datetime(2026, 12, 2, tzinfo=UTC),
        ended_at=None,
    )


async def test_fallback_on_db_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom(hazard: str, kind: str) -> None:
        raise ConnectionError("db giù")

    monkeypatch.setattr(mod.lab_parameters_repo, "active", boom)
    with structlog.testing.capture_logs() as logs:
        rule, version_id = await mod.active_rule(H)
    assert (rule, version_id) == (base_rule(H), None)
    assert any(r["event"] == "lab_params.fallback" for r in logs)


async def test_no_active_version_is_base(monkeypatch: pytest.MonkeyPatch) -> None:
    async def none(hazard: str, kind: str) -> None:
        return None

    monkeypatch.setattr(mod.lab_parameters_repo, "active", none)
    assert await mod.active_rule(H) == (base_rule(H), None)


async def test_overlay_active_version(monkeypatch: pytest.MonkeyPatch) -> None:
    async def active(hazard: str, kind: str) -> ParameterVersion:
        assert (hazard, kind) == ("landslide", "alert_rule")
        return _version({"aggregation": "day", "window_days": 3, "decay": 0.7})

    monkeypatch.setattr(mod.lab_parameters_repo, "active", active)
    rule, version_id = await mod.active_rule(H)
    assert version_id == 7
    assert (rule.aggregation, rule.window_days, rule.decay) == ("day", 3, 0.7)
    assert rule.cutoff == base_rule(H).cutoff


async def test_version_cutoff_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    async def active(hazard: str, kind: str) -> ParameterVersion:
        return _version({"aggregation": "day", "window_days": 2, "decay": 0.5, "cutoff": 0.5})

    monkeypatch.setattr(mod.lab_parameters_repo, "active", active)
    rule, _ = await mod.active_rule(H)
    assert rule.cutoff == 0.5


async def test_invalid_version_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    async def active(hazard: str, kind: str) -> ParameterVersion:
        return _version({"aggregation": "median", "window_days": 0, "decay": 3})

    monkeypatch.setattr(mod.lab_parameters_repo, "active", active)
    with structlog.testing.capture_logs() as logs:
        rule, version_id = await mod.active_rule(H)
    assert (rule, version_id) == (base_rule(H), None)
    assert any(r["event"] == "lab_params.fallback" for r in logs)


async def test_version_outside_promotion_limits_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valida per lo schema, ma fuori dai limiti di `parameter_promotion.yaml`: base."""

    async def active(hazard: str, kind: str) -> ParameterVersion:
        return _version({"aggregation": "max", "window_days": 30, "decay": 0.5, "cutoff": 0.05})

    monkeypatch.setattr(mod.lab_parameters_repo, "active", active)
    with structlog.testing.capture_logs() as logs:
        rule, version_id = await mod.active_rule(H)
    assert (rule, version_id) == (base_rule(H), None)
    assert any(r["event"] == "lab_params.fallback" for r in logs)


@pytest.mark.parametrize("aggregation", ["max", "mean", "ewma"])
async def test_aggregation_other_than_day_falls_back(
    monkeypatch: pytest.MonkeyPatch, aggregation: str
) -> None:
    """R35: finché il valore aggregato non è salvato e servito, testo e numeri
    dell'allerta sono del giorno; una regola su altro li contraddirebbe."""

    async def active(hazard: str, kind: str) -> ParameterVersion:
        return _version({"aggregation": aggregation, "window_days": 2, "decay": 0.5})

    monkeypatch.setattr(mod.lab_parameters_repo, "active", active)
    with structlog.testing.capture_logs() as logs:
        rule, version_id = await mod.active_rule(H)
    assert (rule, version_id) == (base_rule(H), None)
    assert any(r["event"] == "lab_params.fallback" for r in logs)
