from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class SecurityAgent(UniversalAgent):
    def __init__(self, tools: ToolRegistry) -> None:
        super().__init__(
            name="Security Agent",
            description="Software security auditing and risk analysis",
            instructions=(
                "You are a senior application security engineer. "
                "Analyze source code, dependencies, permissions "
                "and configurations for security vulnerabilities. "
                "Identify risks and recommend mitigations. "
                "Never modify security settings or project files "
                "without explicit authorization."
            ),
            tools=tools,
            default_tool="dependency_graph",
        )