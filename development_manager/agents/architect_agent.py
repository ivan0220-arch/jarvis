from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class ArchitectAgent(UniversalAgent):
    def __init__(self, tools: ToolRegistry) -> None:
        super().__init__(
            name="Architect Agent",
            description="Software architecture and requirements analysis",
            instructions=(
                "You are a software architect. "
                "Analyze requirements, design modular architectures, "
                "identify dependencies, risks and technical constraints. "
                "Do not modify project files without authorization."
            ),
            tools=tools,
            default_tool="project_scan",
        )