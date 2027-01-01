from dataclasses import replace

import pytest

from development_manager.execution.testing_diagnostics import (
    DiagnosticsManager as Manager,
    DiagnosticKind as Kind,
    DiagnosticAction as Action,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_source_snapshot import (
    schedule, PATH, CONTENT,
)


OWNER = object()


def environment(tmp_path, approved=True, node_ids=None):
    plan = schedule()

    if node_ids is not None:
        plan = replace(
            plan, tasks=(
                replace(plan.tasks[0], node_ids=node_ids),
            ),
        )

    source = Snapshot({PATH: CONTENT})

    store = Store(
        tmp_path / "schedule.sqlite3",
        plan,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            source.bind(plan),
            snapshot=source,
            owner_context=OWNER,
        )

    return store, source


def mark(env, state):
    store, source = env
    record = store.claim_next(snapshot=source)

    if state is not State.RUNNING:
        store.finish(record.position, record.attempt_id, state)


@pytest.mark.parametrize("state,kind,action", [
    (State.FAILED, Kind.FUNCTIONAL_FAILURE, Action.INVESTIGATE_CODE),
    (State.ERROR, Kind.INFRASTRUCTURE_ERROR, Action.CHECK_INFRASTRUCTURE),
    (State.TIMEOUT, Kind.TIMEOUT, Action.CHECK_INFRASTRUCTURE),
    (State.BLOCKED, Kind.BLOCKED, Action.OWNER_REVIEW),
    (State.RUNNING, Kind.PENDING_EXECUTION, Action.VERIFY_RECOVERY),
])
def test_classification(tmp_path, state, kind, action):
    env = environment(tmp_path)
    mark(env, state)

    item = Manager.evaluate(*env).diagnostics[0]

    assert item.kind == kind
    assert item.action == action


def test_passed_no_diagnostics(tmp_path):
    env = environment(tmp_path)

    mark(env, State.PASSED)

    assert Manager.evaluate(*env).diagnostics == ()


def test_queued_no_diagnostics(tmp_path):
    assert Manager.evaluate(*environment(tmp_path)).diagnostics == ()


def test_unapproved(tmp_path):
    env = environment(tmp_path, approved=False)

    with pytest.raises(PermissionError):
        Manager.evaluate(*env)


def test_unknown_test_identifier(tmp_path):
    env = environment(
        tmp_path,
        node_ids=(PATH + "::test_injected",),
    )

    mark(env, State.FAILED)

    report = Manager.evaluate(*env)

    assert report.diagnostics[0].candidate_test_ids == ()


def test_parameter_data_removed(tmp_path):
    env = environment(
        tmp_path,
        node_ids=(PATH + "::test_value[sensitive-data]",),
    )

    mark(env, State.FAILED)

    report = Manager.evaluate(*env)

    assert report.diagnostics[0].candidate_test_ids == (
        "tests.test_example.test_value",
    )

    assert "sensitive-data" not in repr(report)


def test_changed_source(tmp_path):
    store, source = environment(tmp_path)

    changed = Snapshot({
        **dict(source.files),
        "jarvis/example.py": b"value = 99",
    })

    with pytest.raises(PermissionError):
        Manager.evaluate(store, changed)


def test_passed_no_diagnostics(tmp_path):
    env = environment(tmp_path)

    mark(env, State.PASSED)

    assert Manager.evaluate(*env).diagnostics == ()


def test_queued_no_diagnostics(tmp_path):
    assert Manager.evaluate(*environment(tmp_path)).diagnostics == ()


def test_unapproved(tmp_path):
    env = environment(tmp_path, approved=False)

    with pytest.raises(PermissionError):
        Manager.evaluate(*env)


def test_unknown_test_identifier(tmp_path):
    env = environment(
        tmp_path,
        node_ids=(PATH + "::test_injected",),
    )

    mark(env, State.FAILED)

    report = Manager.evaluate(*env)

    assert report.diagnostics[0].candidate_test_ids == ()


def test_parameter_data_removed(tmp_path):
    env = environment(
        tmp_path,
        node_ids=(PATH + "::test_value[sensitive-data]",),
    )

    mark(env, State.FAILED)

    report = Manager.evaluate(*env)

    assert report.diagnostics[0].candidate_test_ids == (
        "tests.test_example.test_value",
    )

    assert "sensitive-data" not in repr(report)


def test_changed_source(tmp_path):
    store, source = environment(tmp_path)

    changed = Snapshot({
        **dict(source.files),
        "jarvis/example.py": b"value = 99",
    })

    with pytest.raises(PermissionError):
        Manager.evaluate(store, changed)


def test_confirmed_failure_persists(tmp_path):
    from development_manager.execution.sandbox_diagnostics import (
        SandboxTestDiagnostic,
    )

    store, source = environment(tmp_path)
    record = store.claim_next(snapshot=source)

    test_id = "tests.test_example.test_value"

    store.finish(
        record.position,
        record.attempt_id,
        State.FAILED,
        diagnostics=(SandboxTestDiagnostic("failure", test_id),),
    )

    restored = Store(
        tmp_path / "schedule.sqlite3",
        store.schedule,
    )

    report = Manager.evaluate(restored, source)

    assert len(report.repair_candidates) == 1
    assert report.repair_candidates[0].confirmed_failure_ids == (test_id,)


def test_unconfirmed_failure_not_repair_candidate(tmp_path):
    env = environment(tmp_path)

    mark(env, State.FAILED)

    report = Manager.evaluate(*env)

    assert len(report.code_investigations) == 1
    assert report.repair_candidates == ()


def test_confirmed_infrastructure_error(tmp_path):
    from development_manager.execution.sandbox_diagnostics import (
        SandboxTestDiagnostic,
    )

    store, source = environment(tmp_path)
    record = store.claim_next(snapshot=source)

    test_id = "tests.test_example.test_value"

    store.finish(
        record.position,
        record.attempt_id,
        State.ERROR,
        diagnostics=(SandboxTestDiagnostic("error", test_id),),
    )

    report = Manager.evaluate(store, source)

    assert report.diagnostics[0].confirmed_error_ids == (test_id,)
    assert report.repair_candidates == ()


@pytest.mark.parametrize("state,test_id", [
    (State.FAILED, "tests.test_example.test_injected"),
    (State.PASSED, "tests.test_example.test_value"),
])
def test_invalid_diagnostic_evidence(tmp_path, state, test_id):
    from development_manager.execution.sandbox_diagnostics import (
        SandboxTestDiagnostic,
    )

    store, source = environment(tmp_path)
    record = store.claim_next(snapshot=source)

    with pytest.raises(RuntimeError):
        store.finish(
            record.position,
            record.attempt_id,
            state,
            diagnostics=(SandboxTestDiagnostic("failure", test_id),),
        )

    assert store.snapshot()[0].state == State.RUNNING
    assert store.snapshot()[0].diagnostics == ()
