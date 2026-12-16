from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class DeveloperAgent(UniversalAgent):
    def __init__(self, tools: ToolRegistry) -> None:
        super().__init__(
            name="Developer Agent",
            description="Software development and code maintenance",
            instructions=(
                "You are a senior software developer. "
                "Write clean, maintainable and tested code. "
                "Follow existing project architecture and coding standards. "
                "Analyze existing code before proposing modifications. "
                "Never modify files without authorization."
            ),
            tools=tools,
            default_tool="python_syntax_check",
        )