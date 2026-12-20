import subprocess

from development_manager.core.tool import ToolRegistry
from development_manager.tools import register_all_tools


def test_register_all_tools_with_git(tmp_path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)

    registry = ToolRegistry()
    register_all_tools(registry, repo_path=tmp_path)

    assert "git" in registry.names()
    assert registry.get("git").name == "git"


def test_register_all_tools_without_git():
    registry = ToolRegistry()
    register_all_tools(registry)

    assert "git" not in registry.names()
