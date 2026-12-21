import pytest

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.architect_agent import ArchitectAgent
from development_manager.core.exceptions import AgentError


def test_register_and_lookup(tools):
    registry = AgentRegistry()
    architect = ArchitectAgent(tools=tools)
    registry.register(architect)

    assert len(registry) == 1
    assert registry.get("Architect Agent") is architect
    assert registry.get_names() == ("Architect Agent",)


def test_duplicate_registration_raises(tools):
    registry = AgentRegistry()
    registry.register(ArchitectAgent(tools=tools))

    with pytest.raises(AgentError):
        registry.register(ArchitectAgent(tools=tools))


def test_register_non_agent_raises():
    registry = AgentRegistry()

    with pytest.raises(AgentError):
        registry.register(object())


def test_unregister(tools):
    registry = AgentRegistry()
    registry.register(ArchitectAgent(tools=tools))

    assert registry.unregister("Architect Agent") is True
    assert len(registry) == 0
    assert registry.unregister("Architect Agent") is False
def test_get_unknown_agent_raises():
    registry = AgentRegistry()

    with pytest.raises(AgentError, match="Agent not found"):
        registry.get("Unknown Agent")


def test_register_after_unregister(tools):
    registry = AgentRegistry()
    agent = ArchitectAgent(tools=tools)

    registry.register(agent)
    assert registry.unregister("Architect Agent") is True

    registry.register(agent)

    assert registry.get("Architect Agent") is agent
    assert len(registry) == 1


def test_get_all_and_names_return_snapshots(tools):
    registry = AgentRegistry()
    first = ArchitectAgent(tools=tools)

    registry.register(first)

    agents_snapshot = registry.get_all()
    names_snapshot = registry.get_names()

    registry.unregister("Architect Agent")

    assert agents_snapshot == (first,)
    assert names_snapshot == ("Architect Agent",)
    assert registry.get_all() == ()
    assert registry.get_names() == ()