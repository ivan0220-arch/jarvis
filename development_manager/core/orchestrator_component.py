from __future__ import annotations

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import ComponentMetadata, ComponentState
from development_manager.core.exceptions import ComponentError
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
        self._orchestrator = Orchestrator(
            agent_registry,
            accepting_tasks=lambda: self.state == ComponentState.RUNNING,
        )

    @property
    def orchestrator(self) -> Orchestrator:
        return self._orchestrator

    @property
    def agent_registry(self) -> AgentRegistry:
        return self._agents

    async def _stop_agents(self, rollback=False) -> list[str]:
        errors: list[str] = []

        for agent in reversed(tuple(self._agents)):
            if agent.state == ComponentState.FAILED:
                if not rollback:
                    errors.append(agent.metadata.name)
                continue

            if rollback and agent.state not in {
                ComponentState.READY,
                ComponentState.RUNNING,
            }:
                continue

            try:
                await agent.stop()

            except Exception:
                errors.append(agent.metadata.name)

                self._logger.exception(
                    "Failed to stop agent: %s",
                    agent.metadata.name,
                )

        return errors

    async def on_initialize(self) -> None:
        try:
            for agent in self._agents:
                await agent.initialize()

        except Exception:
            errors = await self._stop_agents(rollback=True)

            if errors:
                self._logger.error(
                    "Initialization rollback failures: %s",
                    ", ".join(errors),
                )

            raise

        self._logger.info(
            "OrchestratorComponent initialized %d agents",
            len(self._agents),
        )

    async def on_start(self) -> None:
        try:
            for agent in self._agents:
                await agent.start()

        except Exception:
            errors = await self._stop_agents(rollback=True)

            if errors:
                self._logger.error(
                    "Startup rollback failures: %s",
                    ", ".join(errors),
                )

            raise

        self._logger.info(
            "OrchestratorComponent started %d agents",
            len(self._agents),
        )

    async def on_stop(self) -> None:
        errors = await self._stop_agents()

        if errors:
            raise ComponentError(
                "Agents failed to stop: " + ", ".join(errors)
            )
