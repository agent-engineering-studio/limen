"""All'avvio il worker prepara il database, poi registra i job.

`limen-core` è il solo processo che migra: l'API aspetta lo schema
(`wait_for_schema`). Se il worker registrasse i job prima delle migrazioni,
scriverebbe su tabelle che non ci sono ancora.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from limen.cli import worker as worker_mod
from tests.unit.test_worker_split import _patch_lifecycle


@pytest.mark.asyncio
async def test_worker_prepares_database_before_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_lifecycle(monkeypatch)
    ordine: list[str] = []

    async def _migrate() -> list[str]:
        ordine.append("migrate")
        return []

    async def _passwords(_settings: Any) -> None:
        ordine.append("passwords")

    async def _mlflow(_settings: Any) -> None:
        ordine.append("mlflow")

    async def _jobs(_scheduler: Any, _deps: Any) -> list[str]:
        ordine.append("jobs")
        return []

    monkeypatch.setattr(worker_mod, "run_migrations", _migrate)
    monkeypatch.setattr(worker_mod, "imposta_password_dei_ruoli", _passwords)
    monkeypatch.setattr(worker_mod, "crea_database_mlflow", _mlflow)
    monkeypatch.setattr(worker_mod, "register_jobs", _jobs)

    assert await asyncio.wait_for(worker_mod.run(), timeout=10) == 0
    assert ordine == ["migrate", "passwords", "mlflow", "jobs"]


@pytest.mark.asyncio
async def test_worker_does_not_start_if_database_preparation_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _patch_lifecycle(monkeypatch)

    async def _migrate() -> list[str]:
        raise RuntimeError("postgres non raggiungibile")

    async def _niente(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(worker_mod, "run_migrations", _migrate)
    monkeypatch.setattr(worker_mod, "imposta_password_dei_ruoli", _niente)
    monkeypatch.setattr(worker_mod, "crea_database_mlflow", _niente)

    assert await worker_mod.run() == 1
    assert events["closed"] == 1
    assert events["registered"] is False


@pytest.mark.asyncio
async def test_api_refuses_to_start_without_the_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    """L'API aspetta lo schema completo e non migra: se manca, non parte."""
    from limen.api import main as api_main
    from limen.data import migrate

    async def _init(*_a: Any, **_k: Any) -> object:
        return object()

    async def _vietato(*_a: Any, **_k: Any) -> list[str]:
        raise AssertionError("l'API non applica migrazioni")

    asked: list[dict[str, Any]] = []

    async def _mai(**kw: Any) -> bool:
        asked.append(kw)
        return False

    monkeypatch.setattr(migrate, "run_migrations", _vietato)
    monkeypatch.setattr(api_main, "init_pool", _init)
    monkeypatch.setattr(api_main, "wait_for_schema", _mai)
    with pytest.raises(RuntimeError, match=r"limen migrate.*limen-core"):
        async with api_main._lifespan_default(api_main.FastAPI()):
            pass
    # Il default (`complete=True`): pronta solo con tutte le migrazioni.
    assert asked == [{}]
