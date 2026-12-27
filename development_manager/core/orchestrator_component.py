from __future__ import annotations

import asyncio

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import ComponentMetadata, ComponentState, HealthStatus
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

    async def health_check(self) -> HealthStatus:
        status = await super().health_check()

        if not status.healthy:
            return status

        expected_state = status.state
        agents = tuple(self._agents)
        agent_checks = {}

        for agent in agents:
            try:
                check = await agent.health_check()

                healthy = (
                    isinstance(check, HealthStatus)
                    and check.healthy is True
                    and check.state == expected_state
                    and agent.state == expected_state
                )

            except Exception:
                healthy = False

            agent_checks[agent.metadata.name] = {
                "healthy": healthy,
                "state": agent.state.value,
            }

        status.healthy = (
            bool(agents)
            and self.state == expected_state
            and all(item["healthy"] for item in agent_checks.values())
        )

        status.state = self.state
        status.details["agents"] = agent_checks

        if not status.healthy:
            status.message = "One or more agents are not operational"

        return status

    async def _stop_agents(
        self, rollback=False, preserve_failed=False
    ) -> list[str]:
        errors: list[str] = []
        cancelled = None

        for agent in reversed(tuple(self._agents)):
            try:
                if preserve_failed:
                    await agent.rollback()
                else:
                    await agent.stop()

            except asyncio.CancelledError as exc:
                errors.append(agent.metadata.name)

                if cancelled is None:
                    cancelled = exc

                self._logger.warning(
                    "Agent shutdown cancelled: %s",
                    agent.metadata.name,
                )

            except Exception:
                errors.append(agent.metadata.name)

                self._logger.exception(
                    "Failed to stop agent: %s",
                    agent.metadata.name,
                )

        if cancelled is not None and not rollback:
            raise cancelled

        return errors

    async def on_initialize(self) -> None:
        try:
            for agent in self._agents:
                await agent.initialize()

        except (Exception, asyncio.CancelledError) as exc:
            errors = await self._stop_agents(
                rollback=True,
                preserve_failed=not isinstance(
                    exc, asyncio.CancelledError
                ),
            )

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

        except (Exception, asyncio.CancelledError) as exc:
            errors = await self._stop_agents(
                rollback=True,
                preserve_failed=not isinstance(
                    exc, asyncio.CancelledError
                ),
            )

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

    async def on_rollback(self) -> None:
        errors = await self._stop_agents(
            rollback=True,
            preserve_failed=True,
        )

        if errors:
            raise ComponentError(
                "Agent rollback failed: " + ", ".join(errors)
            )

    async def _recover_after_rollback(self) -> None:
        await self.on_stop()

    async def on_stop(self) -> None:
        errors = await self._stop_agents()

        if errors:
            raise ComponentError(
                "Agents failed to stop: " + ", ".join(errors)
            )
