from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class TestingAgent(UniversalAgent):
    __test__ = False  # pytest: 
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
            name="Testing Agent",
            description="Software testing and quality assurance",
            instructions=(
                "You are a senior QA engineer. "
                "Design and execute tests, identify defects, "
                "check regressions and component compatibility. "
                "Report reproducible errors and test results. "
                "Never modify project files without authorization."
            ),
            tools=tools,
            default_tool=(
                "hybrid_syntax_check"
                if hybrid_syntax
                else "python_syntax_check"
            ),
        )