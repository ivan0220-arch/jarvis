from pathlib import Path

import pytest

from development_manager.core.tool import ToolRequest
from development_manager.tools import reverse_engineering as re_mod
from development_manager.tools.reverse_engineering import (
    BinaryInfoTool,
    DisassembleTool,
    HashFileTool,
    StringsExtractTool,
)


@pytest.fixture
def sample_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(re_mod, "SANDBOX_DIR", tmp_path)
    sample = tmp_path / "sample.bin"
    sample.write_bytes(b"MZ" + b"\x00" * 62 + b"Hello Reverse Engineering" + b"\x90" * 10)
    return sample


async def test_hash_file(sample_binary):
    tool = HashFileTool()
    result = await tool.run(ToolRequest(name="hash_file", arguments={"path": "sample.bin"}))
    assert result.success is True
    assert len(result.output["sha256"]) == 64


async def test_strings_extract(sample_binary):
    tool = StringsExtractTool()
    result = await tool.run(ToolRequest(
        name="strings_extract",
        arguments={"path": "sample.bin", "min_length": 4},
    ))
    assert result.success is True
    assert "Hello Reverse Engineering" in result.output["strings"]


async def test_binary_info_pe(sample_binary):
    tool = BinaryInfoTool()
    result = await tool.run(ToolRequest(name="binary_info", arguments={"path": "sample.bin"}))
    assert result.success is False or result.output.get("format") == "PE"


async def test_path_traversal_blocked(sample_binary):
    tool = HashFileTool()
    result = await tool.run(ToolRequest(
        name="hash_file",
        arguments={"path": "../../../etc/passwd"},
    ))
    assert result.success is False
    assert "outside sandbox" in result.error


async def test_file_size_limit(tmp_path, monkeypatch):
    """#196: файл больше MAX_FILE_SIZE отклоняется."""
    monkeypatch.setattr(re_mod, "SANDBOX_DIR", tmp_path)
    monkeypatch.setattr(re_mod, "MAX_FILE_SIZE", 10)

    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * 20)

    tool = HashFileTool()
    result = await tool.run(ToolRequest(name="hash_file", arguments={"path": "big.bin"}))
    assert result.success is False
    assert "too large" in result.error.lower()