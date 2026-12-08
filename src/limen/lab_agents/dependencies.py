"""Il container di `lab-agents`: le impostazioni, la fabbrica LLM e il grounding.

Solo questo servizio costruisce una fabbrica di modelli. L'API e `limen-core`
usano :class:`limen.api.dependencies.AppDependencies`, che non ne ha: il test
dei confini (`tests/unit/test_service_boundaries.py`) lo tiene vero. I job con
un modello non punteggiano e non allertano, quindi qui non servono motori né
dispatcher.
"""

from __future__ import annotations

from dataclasses import dataclass

from limen.agents.grounding.service import GroundingService
from limen.agents.llm_factory.base import LlmClientFactory
from limen.config.settings import Settings, get_settings
from limen.data.caching.postgres_cache import PostgresCache


@dataclass(slots=True)
class LabAgentsDependencies:
    """Ciò che i job con un modello (narrativa, fedeltà, eventi, planner) ricevono."""

    settings: Settings
    llm_factory: LlmClientFactory
    # Solo con `kg.enabled`.
    grounding_service: GroundingService | None = None

    @classmethod
    def build(
        cls,
        *,
        settings: Settings | None = None,
        llm_factory: LlmClientFactory | None = None,
    ) -> LabAgentsDependencies:
        """``llm_factory`` di default è quella risolta dall'ambiente; i test passano uno stub."""
        from limen.agents.llm_factory.resolver import resolve_llm_factory

        s = settings or get_settings()
        grounding = GroundingService(settings=s.kg, cache=PostgresCache()) if s.kg.enabled else None
        return cls(
            settings=s,
            llm_factory=llm_factory or resolve_llm_factory(s),
            grounding_service=grounding,
        )
