import hashlib

import pytest

from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
    TestSourceError,
)
from development_manager.execution.testing_scheduler import (
    TestSchedule as Schedule,
)
from development_manager.execution.testing_selector import (
    SelectedTestFile,
)
from development_manager.execution.testing_profiles import (
    TestPlatform as Platform,
    TestCategory as Category,
)


PATH = "tests/test_example.py"
CONTENT = b"def test_value():\n    assert True\n"


def schedule(content=CONTENT):
    return Schedule(
        plan_digest="a" * 64,
        tasks=(
            SelectedTestFile(
                path=PATH,
                sha256=hashlib.sha256(content).hexdigest(),
                platform=Platform.WINDOWS,
                category=Category.UNIT,
                timeout_seconds=30,
                node_ids=(PATH + "::test_value",),
            ),
        ),
    )


def test_stable_digest():
    first = Snapshot({PATH: CONTENT})
    second = Snapshot({PATH: CONTENT})

    assert first.digest == second.digest
    assert len(first.digest) == 64


def test_snapshot_immutable():
    files = {PATH: CONTENT}
    snapshot = Snapshot(files)

    files[PATH] = b"changed"

    assert dict(snapshot.files)[PATH] == CONTENT


def test_changed_source():
    first = Snapshot({PATH: CONTENT})
    second = Snapshot({PATH: b"changed"})

    assert first.digest != second.digest


def test_schedule_binding():
    snapshot = Snapshot({PATH: CONTENT})

    assert len(snapshot.bind(schedule())) == 64


def test_changed_source_binding():
    first = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 1",
    })

    second = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 2",
    })

    assert first.bind(schedule()) != second.bind(schedule())


def test_changed_test_blocked():
    snapshot = Snapshot({PATH: b"changed"})

    with pytest.raises(TestSourceError):
        snapshot.bind(schedule())


def test_missing_test_blocked():
    snapshot = Snapshot({"jarvis/example.py": b"value = 1"})

    with pytest.raises(TestSourceError):
        snapshot.bind(schedule())


@pytest.mark.parametrize("path", [
    "../example.py",
    "jarvis/../example.py",
    "jarvis/.env",
    "jarvis/data/example.py",
    "jarvis/logs/example.py",
    "jarvis/CON.py",
    "jarvis/NUL.py",
    "C:/example.py",
    "jarvis/database.sqlite3",
])
def test_unsafe_path(path):
    with pytest.raises(TestSourceError):
        Snapshot({path: b"content"})


def test_case_collision():
    with pytest.raises(TestSourceError):
        Snapshot({
            "jarvis/example.py": b"a",
            "jarvis/Example.py": b"b",
        })


def test_invalid_content():
    with pytest.raises(TestSourceError):
        Snapshot({PATH: "not bytes"})
