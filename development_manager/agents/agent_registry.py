from typing import Iterator

from development_manager.agents.base_agent import BaseAgent
from development_manager.core.exceptions import AgentError


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        if not isinstance(agent, BaseAgent):
            raise AgentError(
                f"Expected BaseAgent, got {type(agent).__name__}"
            )

        name = agent.metadata.name

        if name in self._agents:
            raise AgentError(
                f"Agent already registered: {name}"
            )

        self._agents[name] = agent

    def unregister(self, name: str) -> bool:
        return self._agents.pop(name, None) is not None

    def get(self, name: str) -> BaseAgent:
        agent = self._agents.get(name)

        if agent is None:
            raise AgentError(
                f"Agent not found: {name}"
            )

        return agent

    def get_all(self) -> tuple[BaseAgent, ...]:
        return tuple(self._agents.values())

    def get_names(self) -> tuple[str, ...]:
        return tuple(self._agents.keys())

    def __len__(self) -> int:
        return len(self._agents)

    def __iter__(self) -> Iterator[BaseAgent]:
        return iter(self._agents.values())