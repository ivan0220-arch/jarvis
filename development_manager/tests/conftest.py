from __future__ import annotations
import os

# --- Test environment overrides ---
os.environ["JARVIS_AUTH_DISABLED"] = "1"
os.environ.setdefault("JARVIS_PASSWORD", "test-password")
os.environ.setdefault("JARVIS_SECRET_KEY", "test-secret-key-for-pytest-only")
os.environ.pop("TELEGRAM_ALLOWED_IDS", None)

import pytest

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.architect_agent import ArchitectAgent
from development_manager.agents.developer_agent import DeveloperAgent
from development_manager.agents.security_agent import SecurityAgent
from development_manager.agents.reverse_engineering_agent import ReverseEngineeringAgent
from development_manager.agents.testing_agent import TestingAgent
from development_manager.core.orchestrator_component import (
    OrchestratorComponent,
)
from development_manager.core.tool import ToolRegistry
from development_manager.knowledge.knowledge_base import KnowledgeBase
from development_manager.security.approval_system import ApprovalSystem
from development_manager.tools import register_all_tools


@pytest.fixture
def tools() -> ToolRegistry:
    registry = ToolRegistry()
    register_all_tools(registry)
    return registry


@pytest.fixture
def agent_registry(tools: ToolRegistry) -> AgentRegistry:
    registry = AgentRegistry()
    registry.register(ArchitectAgent(tools=tools))
    registry.register(DeveloperAgent(tools=tools))
    registry.register(TestingAgent(tools=tools))
    registry.register(SecurityAgent(tools=tools))
    registry.register(ReverseEngineeringAgent(tools=tools))
    return registry


@pytest.fixture
def orchestrator_component(
    agent_registry: AgentRegistry,
) -> OrchestratorComponent:
    return OrchestratorComponent(agent_registry)


@pytest.fixture
def kb(tmp_path):
    return KnowledgeBase(tmp_path / "test_kb.sqlite3")


@pytest.fixture
def approval_auto(monkeypatch) -> ApprovalSystem:
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")
    return ApprovalSystem(default_timeout=5.0)


@pytest.fixture
def approval_manual(monkeypatch) -> ApprovalSystem:
    monkeypatch.delenv("DM_AUTO_APPROVE", raising=False)
    return ApprovalSystem(default_timeout=5.0)
@pytest.fixture(autouse=True)
def _reset_login_limiter():
    from jarvis.gateway.api import server as _server
    _server.login_limiter.reset()
    yield