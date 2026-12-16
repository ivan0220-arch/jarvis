
from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.base_agent import (
    AgentTask,
    AgentResult,
)
from development_manager.core.exceptions import AgentError


class Orchestrator:
    def __init__(
        self,
        agent_registry: AgentRegistry,
    ) -> None:
        self.agent_registry = agent_registry

    async def execute_task(
        self,
        agent_name: str,
        task: AgentTask,
    ) -> AgentResult:
        agent = self.agent_registry.get(agent_name)

        if agent.state.value != "running":
            raise AgentError(
                f"Agent is not running: {agent_name} "
                f"(state={agent.state.value})"
            )

        return await agent.execute(task)

    def get_available_agents(self) -> tuple[str, ...]:
        return self.agent_registry.get_names()
