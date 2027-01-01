from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
    ToolRegistry,
)
from development_manager.tools.deterministic import (
    PythonSyntaxCheckTool,
)
from development_manager.tools.linux_syntax_check import (
    LinuxSyntaxCheckTool,
)


class HybridSyntaxCheckTool(Tool):
    name = "hybrid_syntax_check"

    def __init__(self, tools):
        if type(tools) is not ToolRegistry:
            raise TypeError("Invalid tool registry")

        if type(tools.get("python_syntax_check")) is not PythonSyntaxCheckTool:
            raise TypeError("Invalid Windows syntax tool")

        if type(tools.get("linux_syntax_check")) is not LinuxSyntaxCheckTool:
            raise TypeError("Invalid Linux syntax tool")

        self._tools = tools

    def _failure(self, error):
        return ToolResult(
            tool=self.name,
            success=False,
            error=error,
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        if (
            not isinstance(request, ToolRequest)
            or request.name != self.name
            or type(request.arguments) is not dict
            or type(request.context) is not dict
        ):
            return self._failure("Invalid request")

        args = request.arguments

        has_source = "source" in args
        has_path = "path" in args

        if has_source == has_path:
            return self._failure(
                "Provide either source or path"
            )

        if has_source:
            if set(args) - {
                "source", "timeout_seconds", "job_id"
            }:
                return self._failure("Unsupported Linux arguments")

            environment = "linux"
            tool_name = "linux_syntax_check"

        else:
            if set(args) != {"path"}:
                return self._failure("Unsupported Windows arguments")

            if type(args["path"]) is not str or not args["path"]:
                return self._failure("Invalid path")

            environment = "windows"
            tool_name = "python_syntax_check"

        result = await self._tools.execute(
            ToolRequest(
                name=tool_name,
                arguments=dict(args),
                context=dict(request.context),
            )
        )

        return ToolResult(
            tool=self.name,
            success=result.success,
            output={
                "environment": environment,
                "tool": tool_name,
                "result": result.output,
            },
            error=result.error,
        )
