from dataclasses import replace

import pytest

from development_manager.execution.testing_regression import (
    RegressionManager as Manager,
    RegressionState as Result,
)
from development_manager.execution.testing_selector import (
    TestSelectionPlan as Plan,
)
from development_manager.execution.testing_scheduler import (
    TestScheduler as Scheduler,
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
OTHER = "tests/test_other.py"


def environment(tmp_path, full_suite=True, approved=True):
    first = schedule().tasks[0]
    second = replace(
        first, path=OTHER,
        node_ids=(OTHER + "::test_value",),
    )

    plan = Plan(
        registry_digest="a" * 64,
        profiles_digest="b" * 64,
        catalog_digest="c" * 64,
        full_suite=full_suite,
        files=(first, second),
        blockers=(),
    )

    scheduled = Scheduler().build(plan)

    source = Snapshot({PATH: CONTENT, OTHER: CONTENT})

    store = Store(
        tmp_path / "schedule.sqlite3",
        scheduled,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            source.bind(scheduled),
            owner_context=OWNER,
            snapshot=source,
        )

    return plan, store, source


def complete(env, state=State.PASSED):
    plan, store, source = env
    record = store.claim_next(snapshot=source)
    return store.finish(record.position, record.attempt_id, state)


def test_unapproved(tmp_path):
    env = environment(tmp_path, approved=False)

    assert Manager.evaluate(*env).state == Result.NOT_APPROVED


def test_pending(tmp_path):
    env = environment(tmp_path)
    report = Manager.evaluate(*env)

    assert report.state == Result.PENDING
    assert report.total_files == 2
    assert report.total_cases == 2
    assert not report.successful


def test_running(tmp_path):
    plan, store, source = environment(tmp_path)
    store.claim_next(snapshot=source)

    assert Manager.evaluate(plan, store, source).state == Result.RUNNING


def test_incomplete(tmp_path):
    env = environment(tmp_path)
    complete(env)

    report = Manager.evaluate(*env)

    assert report.state == Result.PENDING
    assert report.passed_cases == 1
    assert not report.successful


@pytest.mark.parametrize("full_suite", [True, False])
def test_passed(tmp_path, full_suite):
    env = environment(tmp_path, full_suite=full_suite)

    complete(env)
    complete(env)

    report = Manager.evaluate(*env)

    assert report.state == Result.PASSED
    assert report.successful
    assert report.passed_cases == 2
    assert not report.coverage_verified
    assert not report.full_regression_passed


def test_failed(tmp_path):
    env = environment(tmp_path)

    complete(env, State.FAILED)
    complete(env)

    assert Manager.evaluate(*env).state == Result.FAILED


@pytest.mark.parametrize("state,expected", [
    (State.ERROR, Result.ERROR),
    (State.TIMEOUT, Result.TIMEOUT),
    (State.BLOCKED, Result.BLOCKED),
])
def test_infrastructure_failure(tmp_path, state, expected):
    env = environment(tmp_path)
    complete(env, state)

    report = Manager.evaluate(*env)

    assert report.state == expected
    assert not report.successful


def test_changed_plan(tmp_path):
    plan, store, source = environment(tmp_path)

    altered = replace(plan, full_suite=False)

    with pytest.raises(ValueError):
        Manager.evaluate(altered, store, source)


def test_changed_source(tmp_path):
    plan, store, source = environment(tmp_path)

    complete((plan, store, source))
    complete((plan, store, source))

    changed = Snapshot({
        **dict(source.files),
        "jarvis/example.py": b"value = 99",
    })

    report = Manager.evaluate(plan, store, changed)

    assert report.state == Result.NOT_APPROVED
    assert not report.successful
