"""Il core non ha job con un modello: stanno in `lab-agents` (Task 5)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from limen.api.jobs import registration
from limen.api.jobs.ids import (
    JOB_BRIEFING_ENRICHMENT,
    JOB_FEDELTA_RACCONTI,
    JOB_QUALITA_DATI,
    JOB_RACCOLTA_EVENTI,
)
from limen.api.jobs.nightly import STEPS
from limen.config.settings import Settings
from limen.lab_agents.jobs import register_ai_jobs


class _Scheduler:
    def __init__(self) -> None:
        self.ids: list[str] = []

    async def add_schedule(self, _fn: Any, **kw: Any) -> None:
        self.ids.append(kw["id"])


def _deps() -> Any:
    return SimpleNamespace(settings=Settings())


async def test_core_registers_no_llm_job() -> None:
    core = _Scheduler()
    # `_deps()` è un SimpleNamespace al posto di AppDependencies: basta ai registri.
    registered_core = await registration.register_jobs(core, _deps())  # type: ignore[arg-type]
    agents = _Scheduler()
    registered_ai = await register_ai_jobs(agents, _deps())  # type: ignore[arg-type]  # idem
    assert set(registered_core).isdisjoint(registered_ai)
    assert set(core.ids).isdisjoint(
        {JOB_BRIEFING_ENRICHMENT, JOB_FEDELTA_RACCONTI, JOB_RACCOLTA_EVENTI, JOB_QUALITA_DATI}
    )


def test_qualita_dati_not_in_nightly_steps() -> None:
    assert "qualita_dati" not in STEPS
