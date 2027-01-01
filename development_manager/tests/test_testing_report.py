import json

import pytest

from development_manager.execution.testing_report import (
    TestReportBuilder as Builder,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic, selected_test_ids,
)
from development_manager.tests.test_testing_diagnostics import (
    environment, mark,
)


def test_queued_report(tmp_path):
    store, snapshot = environment(tmp_path)
    report = Builder.build(store, snapshot)

    assert report.approved
    assert report.total_files == 1
    assert report.passed_cases == 0
    assert report.counts["queued"] == 1


def test_unapproved_report(tmp_path):
    store, snapshot = environment(tmp_path, approved=False)
    report = Builder.build(store, snapshot)

    assert not report.approved
    assert report.counts["queued"] == 1


def test_passed_report(tmp_path):
    env = environment(tmp_path)
    mark(env, State.PASSED)

    report = Builder.build(*env)

    assert report.passed_files == 1
    assert report.passed_cases == report.total_cases
    assert report.counts["passed"] == 1


def test_running_report(tmp_path):
    store, snapshot = environment(tmp_path)
    store.claim_next(snapshot=snapshot)

    report = Builder.build(store, snapshot)

    assert report.counts["running"] == 1
    assert report.passed_cases == 0

def test_failure_diagnostics(tmp_path):
    store, snapshot = environment(tmp_path)
    task = store.claim_next(snapshot=snapshot)

    identifier = sorted(selected_test_ids(
        task.task.path, task.task.node_ids
    ))[0]

    store.finish(
        task.position, task.attempt_id, State.FAILED,
        diagnostics=(SandboxTestDiagnostic("failure", identifier),),
    )

    report = Builder.build(store, snapshot)

    assert report.counts["failed"] == 1
    assert report.files[0].diagnostics[0].test_id == identifier


def test_json_export(tmp_path):
    env = environment(tmp_path)
    mark(env, State.PASSED)

    report = Builder.build(*env)
    data = json.loads(report.serialize())

    assert data["version"] == 1
    assert data["report"]["approved"] is True
    assert data["summary"]["states"]["passed"] == 1


def test_report_digest(tmp_path):
    env = environment(tmp_path)

    first = Builder.build(*env)

    assert first.digest == Builder.build(*env).digest
    assert len(first.digest) == 64

    mark(env, State.PASSED)

    assert Builder.build(*env).digest != first.digest


def test_changed_snapshot_blocked(tmp_path):
    store, snapshot = environment(tmp_path)
    mark((store, snapshot), State.PASSED)

    files = dict(snapshot.files)
    files["jarvis/example.py"] = b"value = 42\n"

    with pytest.raises(RuntimeError):
        Builder.build(store, Snapshot(files))
