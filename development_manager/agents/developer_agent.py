from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class DeveloperAgent(UniversalAgent):
    def __init__(
        self, tools: ToolRegistry, *,
        hybrid_syntax: bool = False,
    ) -> None:
        if type(hybrid_syntax) is not bool:
            raise TypeError("Invalid hybrid configuration")

        if hybrid_syntax:
            from development_manager.tools.hybrid_syntax_check import (
                HybridSyntaxCheckTool,
            )

            if type(tools.get("hybrid_syntax_check")) is not HybridSyntaxCheckTool:
                raise TypeError("Invalid hybrid syntax tool")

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
            default_tool=(
                "hybrid_syntax_check"
                if hybrid_syntax
                else "python_syntax_check"
            ),
        )