import pytest

from development_manager.core.tool import ToolRequest
from development_manager.tools.deterministic import PythonSyntaxCheckTool
from development_manager.security.path_policy import FileAccessPolicy


async def run_syntax(tool, path):
    return await tool.run(
        ToolRequest(
            name="python_syntax_check",
            arguments={"path": str(path)},
        )
    )


async def test_syntax_allows_workspace_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    file = tmp_path / "valid.py"
    file.write_text("x = 1", encoding="utf-8")

    result = await run_syntax(PythonSyntaxCheckTool(), file)

    assert result.success is True


async def test_syntax_rejects_external_file(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()

    file = tmp_path / "external.py"
    file.write_text("x = 1", encoding="utf-8")

    monkeypatch.chdir(root)

    result = await run_syntax(PythonSyntaxCheckTool(), file)

    assert result.success is False


@pytest.mark.parametrize("filename", [".env", "document.txt"])
async def test_syntax_rejects_nonpython_files(
    tmp_path, monkeypatch, filename
):
    monkeypatch.chdir(tmp_path)

    file = tmp_path / filename
    file.write_text("x = 1", encoding="utf-8")

    result = await run_syntax(PythonSyntaxCheckTool(), file)

    assert result.success is False


async def test_syntax_rejects_oversized_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    file = tmp_path / "large.py"
    file.write_bytes(b"#" + b"x" * (2 * 1024 * 1024))

    result = await run_syntax(PythonSyntaxCheckTool(), file)

    assert result.success is False
    assert "size" in result.error.lower()


async def test_syntax_uses_explicit_policy(tmp_path):
    file = tmp_path / "valid.py"
    file.write_text("x = 1", encoding="utf-8")

    tool = PythonSyntaxCheckTool(
        policy=FileAccessPolicy(tmp_path)
    )

    result = await run_syntax(tool, "valid.py")

    assert result.success is True


async def test_syntax_workspace_does_not_follow_cwd(
    tmp_path, monkeypatch
):
    root = tmp_path / "workspace"
    root.mkdir()

    external = tmp_path / "external"
    external.mkdir()

    (root / "inside.py").write_text("x = 1", encoding="utf-8")
    (external / "outside.py").write_text("x = 1", encoding="utf-8")

    monkeypatch.chdir(root)

    tool = PythonSyntaxCheckTool()

    monkeypatch.chdir(external)

    inside = await run_syntax(tool, "inside.py")
    outside = await run_syntax(tool, "outside.py")

    assert inside.success is True
    assert outside.success is False


from development_manager.tools.deterministic import (
    ProjectScanTool,
    DependencyGraphTool,
)


async def run_scan(tool, root):
    return await tool.run(
        ToolRequest(
            name="project_scan",
            arguments={"root": str(root)},
        )
    )


async def test_scan_rejects_external_root(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()

    monkeypatch.chdir(root)

    result = await run_scan(ProjectScanTool(), tmp_path)

    assert result.success is False


async def test_scan_skips_sensitive_directories(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    sensitive = tmp_path / ".ssh"
    sensitive.mkdir()

    (sensitive / "private.py").write_text(
        "import hidden_module",
        encoding="utf-8",
    )

    (tmp_path / "public.py").write_text(
        "import os",
        encoding="utf-8",
    )

    result = await run_scan(ProjectScanTool(), ".")

    assert result.success is True
    assert result.output["module_count"] == 1
    assert "public.py" in result.output["modules"]


async def test_scan_skips_external_symlinks(
    tmp_path, monkeypatch
):
    root = tmp_path / "workspace"
    root.mkdir()

    external = tmp_path / "external.py"
    external.write_text("import hidden_module", encoding="utf-8")

    try:
        (root / "link.py").symlink_to(external)
    except OSError:
        pytest.skip("Symlink creation unavailable")

    monkeypatch.chdir(root)

    result = await run_scan(ProjectScanTool(), ".")

    assert result.success is True
    assert result.output["module_count"] == 0


async def test_scan_rejects_oversized_source(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    (tmp_path / "large.py").write_bytes(
        b"#" + b"x" * (2 * 1024 * 1024)
    )

    result = await run_scan(ProjectScanTool(), ".")

    assert result.success is False
    assert "size" in result.error.lower()


@pytest.mark.parametrize(
    "limits,expected",
    [
        ({"max_files": 1}, "files"),
        ({"max_depth": 1}, "depth"),
        ({"max_entries": 1}, "entries"),
    ],
)
async def test_scan_enforces_limits(tmp_path, limits, expected):
    (tmp_path / "first.py").write_text("pass", encoding="utf-8")
    (tmp_path / "second.py").write_text("pass", encoding="utf-8")

    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)

    (deep / "third.py").write_text("pass", encoding="utf-8")

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        **limits,
    )

    result = await run_scan(tool, ".")

    assert result.success is False
    assert expected in result.error.lower()


async def test_dependency_graph_rejects_external_root(
    tmp_path, monkeypatch
):
    root = tmp_path / "workspace"
    root.mkdir()

    monkeypatch.chdir(root)

    result = await DependencyGraphTool().run(
        ToolRequest(
            name="dependency_graph",
            arguments={
                "root": str(tmp_path),
                "changed": "base.py",
            },
        )
    )

    assert result.success is False


async def test_dependency_graph_uses_shared_policy(tmp_path):
    (tmp_path / "other.py").write_text(
        "import base",
        encoding="utf-8",
    )

    tool = DependencyGraphTool(
        policy=FileAccessPolicy(tmp_path)
    )

    result = await tool.run(
        ToolRequest(
            name="dependency_graph",
            arguments={
                "root": ".",
                "changed": "base.py",
            },
        )
    )

    assert result.success is True
    assert "other.py" in result.output["affected"]

from development_manager.tools.deterministic import (
    ProjectScanTool,
    DependencyGraphTool,
)


async def test_scan_total_bytes_limit(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x = 1")
    (tmp_path / "b.py").write_bytes(b"y = 2")

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        max_total_bytes=9,
    )

    result = await tool.run(
        ToolRequest(name="project_scan")
    )

    assert result.success is False
    assert "bytes" in result.error.lower()


async def test_scan_total_bytes_boundary(tmp_path):
    (tmp_path / "a.py").write_bytes(b"x = 1")
    (tmp_path / "b.py").write_bytes(b"y = 2")

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        max_total_bytes=10,
    )

    result = await tool.run(
        ToolRequest(name="project_scan")
    )

    assert result.success is True
    assert result.output["module_count"] == 2


async def test_scan_import_limit(tmp_path):
    (tmp_path / "a.py").write_text(
        "import os, sys\nimport math\n",
        encoding="utf-8",
    )

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        max_imports=2,
    )

    result = await tool.run(
        ToolRequest(name="project_scan")
    )

    assert result.success is False
    assert "import" in result.error.lower()


async def test_scan_import_boundary(tmp_path):
    (tmp_path / "a.py").write_text(
        "import os\nimport sys\n",
        encoding="utf-8",
    )

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        max_imports=2,
    )

    result = await tool.run(
        ToolRequest(name="project_scan")
    )

    assert result.success is True


async def test_scan_import_limit_across_files(tmp_path):
    (tmp_path / "a.py").write_text(
        "import os", encoding="utf-8"
    )
    (tmp_path / "b.py").write_text(
        "import sys", encoding="utf-8"
    )

    tool = ProjectScanTool(
        policy=FileAccessPolicy(tmp_path),
        max_imports=1,
    )

    result = await tool.run(
        ToolRequest(name="project_scan")
    )

    assert result.success is False


async def test_dependency_graph_respects_byte_limit(tmp_path):
    (tmp_path / "a.py").write_text(
        "import os", encoding="utf-8"
    )

    tool = DependencyGraphTool(
        policy=FileAccessPolicy(tmp_path),
        max_total_bytes=1,
    )

    result = await tool.run(
        ToolRequest(
            name="dependency_graph",
            arguments={"changed": "os"},
        )
    )

    assert result.success is False


@pytest.mark.parametrize(
    "limits",
    [
        {"max_total_bytes": 0},
        {"max_total_bytes": -1},
        {"max_total_bytes": True},
        {"max_imports": 0},
        {"max_imports": -1},
        {"max_imports": True},
    ],
)
def test_scan_rejects_invalid_resource_limits(tmp_path, limits):
    with pytest.raises(ValueError):
        ProjectScanTool(
            policy=FileAccessPolicy(tmp_path),
            **limits,
        )
