from development_manager.core.tool import ToolRequest


async def test_echo(tools):
    result = await tools.get("echo").run(
        ToolRequest(name="echo", arguments={"hello": "world"})
    )
    assert result.success is True
    assert result.output["arguments"] == {"hello": "world"}


async def test_python_syntax_check_valid(tools):
    result = await tools.get("python_syntax_check").run(
        ToolRequest(
            name="python_syntax_check",
            arguments={"path": "development_manager/core/tool.py"},
        )
    )
    assert result.success is True
    assert result.output["valid"] is True


async def test_python_syntax_check_missing_path(tools):
    result = await tools.get("python_syntax_check").run(
        ToolRequest(name="python_syntax_check", arguments={})
    )
    assert result.success is False
    assert "path" in result.error


async def test_python_syntax_check_file_not_found(tools):
    result = await tools.get("python_syntax_check").run(
        ToolRequest(
            name="python_syntax_check",
            arguments={"path": "nonexistent/file.py"},
        )
    )
    assert result.success is False
    assert "not found" in result.error.lower()


async def test_project_scan(tools):
    result = await tools.get("project_scan").run(
        ToolRequest(name="project_scan", arguments={"root": "."})
    )
    assert result.success is True
    assert result.output["module_count"] > 0


async def test_dependency_graph(tools):
    result = await tools.get("dependency_graph").run(
        ToolRequest(
            name="dependency_graph",
            arguments={
                "root": ".",
                "changed": "development_manager/core/tool.py",
            },
        )
    )
    assert result.success is True
    assert result.output["affected_count"] > 0