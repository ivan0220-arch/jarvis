import base64
import hashlib
import json
import subprocess
import sys

import pytest

from development_manager.execution.sandbox_prepare import (
    SANDBOX_PREPARE_PROGRAM,
)


def item(path="jarvis/example.py", content=b"x = 1\n"):
    return {
        "path": path,
        "content": base64.b64encode(content).decode("ascii"),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def execute(raw):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", SANDBOX_PREPARE_PROGRAM],
        input=raw,
        capture_output=True,
        timeout=15,
    )

    return result.returncode, json.loads(result.stdout)


def prepare(*files):
    return execute(json.dumps({"files": files}).encode())


def test_valid_payload():
    code, result = prepare(item())

    assert code == 0
    assert result["status"] == "prepared"
    assert result["files"] == 1
    assert result["syntax_errors"] == []


def test_syntax_error_detected():
    code, result = prepare(item(content=b"def broken("))

    assert code == 0
    assert result["syntax_errors"] == ["jarvis/example.py"]


def test_source_is_not_executed():
    code, result = prepare(
        item(content=b'raise RuntimeError("must not execute")')
    )

    assert code == 0
    assert result["syntax_errors"] == []


def test_hash_mismatch():
    entry = item()
    entry["sha256"] = "0" * 64

    code, result = prepare(entry)

    assert code == 2
    assert result["status"] == "error"


@pytest.mark.parametrize("path", [
    "../evil.py",
    "jarvis/../evil.py",
    "jarvis/.env",
    "jarvis\\evil.py",
])
def test_invalid_path(path):
    code, result = prepare(item(path=path))

    assert code == 2
    assert result["status"] == "error"


def test_duplicate_path():
    code, result = prepare(
        item("jarvis/Example.py"),
        item("jarvis/example.py"),
    )

    assert code == 2


def test_path_collision():
    code, result = prepare(
        item("jarvis/a.py"),
        item("jarvis/a.py/b.py"),
    )

    assert code == 2


def test_invalid_json():
    code, result = execute(b"invalid JSON")

    assert code == 2
    assert result["status"] == "error"
