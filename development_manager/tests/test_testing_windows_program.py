import json
import subprocess
import sys

from development_manager.execution.testing_windows_program import (
    WINDOWS_PYTEST_PROGRAM,
)


def execute(tmp_path, source, node="test_value"):
    root = tmp_path / "source"
    root.mkdir()

    path = "test_example.py"
    (root / path).write_text(source, encoding="utf-8")

    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nasyncio_mode = auto\n",
        encoding="utf-8",
    )

    request = tmp_path / "request.json"

    request.write_text(json.dumps({
        "path": path,
        "node_ids": [path + "::" + node],
    }), encoding="utf-8")

    process = subprocess.run(
        [
            sys.executable, "-I", "-B", "-c",
            WINDOWS_PYTEST_PROGRAM, str(request),
        ],
        cwd=root,
        capture_output=True,
        timeout=30,
    )

    report = json.loads(
        (tmp_path / "report.json").read_bytes()
    )

    assert process.returncode == report["exit_code"]

    return report


def test_success(tmp_path):
    report = execute(
        tmp_path, "def test_value():\n    assert True\n"
    )

    assert report["collection_matched"]
    assert report["passed"] == 1
    assert report["exit_code"] == 0


def test_failure(tmp_path):
    report = execute(
        tmp_path, "def test_value():\n    assert False\n"
    )

    assert report["failed"] == 1
    assert report["exit_code"] == 1


def test_collection_mismatch(tmp_path):
    report = execute(
        tmp_path,
        "def test_value():\n"
        "    open('executed.txt', 'w').close()\n",
        node="test_unapproved",
    )

    assert not report["collection_matched"]
    assert report["exit_code"] != 0
    assert not (tmp_path / "source/executed.txt").exists()


def test_async(tmp_path):
    report = execute(
        tmp_path,
        "import asyncio\n"
        "async def test_value():\n"
        "    await asyncio.sleep(0.01)\n"
        "    assert True\n",
    )

    assert report["passed"] == 1
    assert report["exit_code"] == 0


def test_skipped(tmp_path):
    report = execute(
        tmp_path,
        "import pytest\n"
        "def test_value():\n"
        "    pytest.skip('Unavailable')\n",
    )

    assert report["skipped"] == 1
    assert report["passed"] == 0
