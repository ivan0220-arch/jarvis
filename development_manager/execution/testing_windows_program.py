WINDOWS_PYTEST_PROGRAM = r"""
import json
import os
import sys

from pathlib import Path

os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ.pop("PYTEST_ADDOPTS", None)
os.environ.pop("PYTEST_PLUGINS", None)

import pytest

root = Path.cwd().resolve()
request_path = Path(sys.argv[1]).resolve()

request = json.loads(request_path.read_bytes())
expected = tuple(sorted(request["node_ids"]))

sys.path.insert(0, str(root))


class Guard:
    matched = False

    def pytest_collection_finish(self, session):
        actual = tuple(sorted(item.nodeid for item in session.items))

        self.matched = actual == expected and bool(actual)

        if not self.matched:
            raise pytest.UsageError("Approved collection mismatch")

    def pytest_runtest_logreport(self, report):
        if report.skipped:
            counts["skipped"] += 1
        elif report.failed:
            key = "failed" if report.when == "call" else "errors"
            counts[key] += 1

            if report.nodeid in expected and len(diagnostics) < 32:
                node = report.nodeid.split("[", 1)[0]
                path, name = node.split("::", 1)

                item = {
                    "kind": "failure" if report.when == "call" else "error",
                    "test_id": (
                        path.removesuffix(".py").replace("/", ".")
                        + "." + name.replace("::", ".")
                    ),
                }

                if item not in diagnostics:
                    diagnostics.append(item)
        elif report.passed and report.when == "call":
            counts["passed"] += 1


counts = {
    "passed": 0,
    "failed": 0,
    "errors": 0,
    "skipped": 0,
}

diagnostics = []
guard = Guard()
"""

WINDOWS_PYTEST_PROGRAM += r"""
config = root / "pyproject.toml"

if not config.is_file():
    config = request_path.parent / "pytest.ini"

code = int(pytest.main([
    "-q",
    "-c", str(config),
    "--rootdir", str(root),
    "-o", "addopts=",
    "-p", "no:cacheprovider",
    "-p", "pytest_asyncio.plugin",
    "-p", "anyio.pytest_plugin",
    "--",
    request["path"],
], plugins=[guard]))

report = {
    "version": 1,
    "collection_matched": guard.matched,
    "diagnostics": diagnostics,
    "exit_code": code,
    **counts,
}

with (request_path.parent / "report.json").open(
    "x", encoding="utf-8"
) as file:
    json.dump(report, file)

raise SystemExit(code)
"""
