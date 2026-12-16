from development_manager.agents.universal_agent import UniversalAgent
from development_manager.core.tool import ToolRegistry


class TestingAgent(UniversalAgent):
    __test__ = False  # pytest: 
    def __init__(self, tools: ToolRegistry) -> None:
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
            default_tool="python_syntax_check",
        )