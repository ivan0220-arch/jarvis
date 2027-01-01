import json
from pathlib import Path

import pytest

from development_manager.execution.testing_registry_scan import scan_local_tests


def pytest_addoption(parser):
    parser.addoption(
        "--jarvis-catalog-output",
        action="store",
        default=None,
    )


def pytest_sessionstart(session):
    output = session.config.getoption("--jarvis-catalog-output")

    if output is None:
        return

    if not session.config.option.collectonly:
        raise pytest.UsageError("Collection-only mode required")

    root = Path(session.config.rootpath).resolve()
    session._jarvis_test_registry = scan_local_tests(root)


def pytest_sessionfinish(session, exitstatus):
    output = session.config.getoption("--jarvis-catalog-output")

    if output is None or exitstatus != pytest.ExitCode.OK:
        return

    root = Path(session.config.rootpath).resolve()
    registry = session._jarvis_test_registry

    if scan_local_tests(root).digest != registry.digest:
        raise pytest.UsageError("Test source changed during collection")

    if not 1 <= len(session.items) <= 20000:
        raise pytest.UsageError("Invalid collection size")

    cases = []
    seen = set()

    for item in session.items:
        path = item.path.resolve().relative_to(root).as_posix()
        record = registry.get(path)
        node_id = item.nodeid

        if (
            record is None
            or not node_id.startswith(path + "::")
            or node_id in seen
            or len(node_id) > 4096
        ):
            raise pytest.UsageError("Invalid collected test")

        seen.add(node_id)

        cases.append({
            "path": path,
            "sha256": record.sha256,
            "node_id": node_id,
        })

    report = {
        "version": 1,
        "registry_digest": registry.digest,
        "snapshot_revision": registry.revision,
        "case_count": len(cases),
        "cases": cases,
    }

    encoded = json.dumps(
        report, sort_keys=True, separators=(",", ":")
    ).encode()

    if len(encoded) > 16 * 1024 * 1024:
        raise pytest.UsageError("Collection report too large")

    with Path(output).open("xb") as file:
        file.write(encoded)
