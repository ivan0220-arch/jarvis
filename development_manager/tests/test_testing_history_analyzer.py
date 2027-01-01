import pytest

from development_manager.execution.testing_history_store import (
    TestHistoryStore as History,
)
from development_manager.execution.testing_history_analyzer import (
    TestHistoryAnalyzer as Analyzer,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
    selected_test_ids,
)
from development_manager.tests.test_testing_diagnostics import environment


@pytest.fixture
def history(tmp_path):
    return History(tmp_path / "history.sqlite3", create=True)


def record(history, root, state, *, confirmed=False):
    root.mkdir()

    store, snapshot = environment(root)
    task = store.claim_next(snapshot=snapshot)

    diagnostics = ()

    if confirmed:
        test_id = sorted(selected_test_ids(
            task.task.path, task.task.node_ids
        ))[0]

        diagnostics = (
            SandboxTestDiagnostic("failure", test_id),
        )

    store.finish(
        task.position, task.attempt_id, state,
        diagnostics=diagnostics,
    )

    history.capture(store, snapshot)

    return task.task.path


def test_empty(history):
    assert Analyzer(history).analyze("tests/test_example.py") is None

def test_success(history, tmp_path):
    path = record(history, tmp_path / "a", State.PASSED)

    result = Analyzer(history).analyze(path)

    assert result.attempts == 1
    assert result.passed == 1
    assert result.failed == 0


def test_repeated_failure(history, tmp_path):
    for name in ("a", "b"):
        path = record(
            history, tmp_path / name,
            State.FAILED, confirmed=True,
        )

    result = Analyzer(history).analyze(path)

    assert result.failed == 2
    assert result.consecutive_failures == 2
    assert len(result.repeated_failure_ids) == 1


def test_recovery(history, tmp_path):
    record(history, tmp_path / "a", State.FAILED)
    path = record(history, tmp_path / "b", State.PASSED)

    result = Analyzer(history).analyze(path)

    assert result.attempts == 2
    assert result.passed == 1
    assert result.failed == 1
    assert result.consecutive_failures == 0


def test_infrastructure_error(history, tmp_path):
    path = record(history, tmp_path / "a", State.ERROR)

    result = Analyzer(history).analyze(path)

    assert result.other == 1
    assert result.failed == 0
    assert result.repeated_failure_ids == ()


def test_history_limit(history, tmp_path):
    record(history, tmp_path / "a", State.FAILED)
    path = record(history, tmp_path / "b", State.PASSED)

    result = Analyzer(history).analyze(path, limit=1)

    assert result.attempts == 1
    assert result.passed == 1
