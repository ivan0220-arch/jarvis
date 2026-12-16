from development_manager.core.tool import ToolRegistry
from development_manager.tools import register_all_tools
from jarvis.core.tool_bridge import JarvisToolBridge


async def test_list_tools(tools):
    bridge = JarvisToolBridge(tools)
    names = bridge.list_tools()

    assert "echo" in names
    assert "python_syntax_check" in names
    assert "project_scan" in names
    assert "dependency_graph" in names


async def test_call_echo(tools):
    bridge = JarvisToolBridge(tools)
    result = await bridge.call("echo", {"hello": "world"})

    assert result["success"] is True
    assert result["tool"] == "echo"
    assert result["output"]["arguments"] == {"hello": "world"}


async def test_call_unknown_tool(tools):
    bridge = JarvisToolBridge(tools)
    result = await bridge.call("nonexistent_tool", {})

    assert result["success"] is False
    assert "not found" in result["error"].lower()
    assert "echo" in result["available_tools"]