from __future__ import annotations

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import ComponentMetadata
from development_manager.core.orchestrator import Orchestrator


class OrchestratorComponent(BaseComponent):
    """Обёртка над Orchestrator, которая проводит агентов
    через жизненный цикл BaseComponent."""

    def __init__(self, agent_registry: AgentRegistry) -> None:
        super().__init__(
            metadata=ComponentMetadata(
                name="Orchestrator",
                version="0.1.0",
                description="Task dispatch across registered agents",
            )
        )
        self._agents = agent_registry
        self._orchestrator = Orchestrator(agent_registry)

    @property
    def orchestrator(self) -> Orchestrator:
        return self._orchestrator

    @property
    def agent_registry(self) -> AgentRegistry:
        return self._agents

    async def on_initialize(self) -> None:
        for agent in self._agents:
            await agent.initialize()
        self._logger.info(
            "OrchestratorComponent initialized %d agents",
            len(self._agents),
        )

    async def on_start(self) -> None:
        for agent in self._agents:
            await agent.start()
        self._logger.info(
            "OrchestratorComponent started %d agents",
            len(self._agents),
        )

    async def on_stop(self) -> None:
        errors: list[str] = []

        for agent in reversed(tuple(self._agents)):
            try:
                await agent.stop()
            except Exception:
                errors.append(agent.metadata.name)
                self._logger.exception(
                    "Failed to stop agent: %s",
                    agent.metadata.name,
                )

        if errors:
            self._logger.error(
                "Agents failed to stop: %s", ", ".join(errors)
            )