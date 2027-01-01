from dataclasses import replace
from uuid import uuid4

import pytest

from development_manager.execution.testing_quality_gate import (
    QualityGate,
    QualityGateState as State,
)
from development_manager.execution.testing_profiles import (
    TestProfile as Profile,
    TestProfileRegistry as Profiles,
)
from development_manager.execution.testing_selector import (
    TestSelector as Selector,
)
from development_manager.execution.testing_scheduler import (
    TestScheduler as Scheduler,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_regression_policy import (
    env, PATH, CONTENT, OTHER,
)


@pytest.fixture
def setup(tmp_path, env):
    def build(approved=True, full=False, extra_files=None):
        original, impact, registry, catalog, second = env

        profiles = Profiles(registry, tuple(
            Profile(
                path=item.path,
                sha256=item.sha256,
                platform=item.platform,
                category=item.category,
                timeout_seconds=item.timeout_seconds,
            )
            for item in (original.files[0], second)
        ))

        platforms = (original.files[0].platform,)

        if full:
            impact = replace(
                impact,
                required_files=(PATH, OTHER),
                full_suite_reasons=("Critical component changed",),
            )

        plan = Selector(registry, profiles, catalog).select(
            impact, available_platforms=platforms,
        )

        schedule = Scheduler().build(plan)
        files = dict(extra_files or {})
        files.update({PATH: CONTENT, OTHER: CONTENT})
        snapshot = Snapshot(files)

        owner = object()

        store = Store(
            tmp_path / ("schedule-" + uuid4().hex + ".sqlite3"),
            schedule,
            create=True,
            owner_authorizer=lambda context: context is owner,
        )

        if approved:
            store.approve(
                snapshot.bind(schedule),
                snapshot=snapshot,
                owner_context=owner,
            )

        return dict(
            plan=plan, store=store, snapshot=snapshot,
            registry=registry, profiles=profiles,
            catalog=catalog, impact=impact,
            available_platforms=platforms,
            expected_source_digest=snapshot.digest,
        )

    return build


def complete(data, state=ScheduleState.PASSED):
    store = data["store"]

    while task := store.claim_next(snapshot=data["snapshot"]):
        store.finish(task.position, task.attempt_id, state)


def evaluate(data):
    return QualityGate.evaluate_tests(**data)

def test_success(setup):
    data = setup()
    complete(data)

    result = evaluate(data)

    assert result.successful
    assert result.state is State.TESTS_PASSED
    assert result.regression.verified_successful


def test_unapproved(setup):
    assert evaluate(setup(approved=False)).state is State.BLOCKED


def test_pending(setup):
    assert evaluate(setup()).state is State.BLOCKED


def test_failed_regression(setup):
    data = setup()
    complete(data, ScheduleState.FAILED)

    assert evaluate(data).state is State.BLOCKED


def test_source_mismatch(setup):
    data = setup()
    data["expected_source_digest"] = "0" * 64

    assert evaluate(data).state is State.BLOCKED


def test_plan_mismatch(setup):
    data = setup()
    data["plan"] = replace(
        data["plan"], profiles_digest="0" * 64
    )

    assert evaluate(data).state is State.BLOCKED

def test_changed_test(setup):
    data = setup()

    snapshot = Snapshot({
        PATH: CONTENT,
        OTHER: CONTENT + b"\n# modified\n",
    })

    data["snapshot"] = snapshot
    data["expected_source_digest"] = snapshot.digest

    result = evaluate(data)

    assert result.state is State.BLOCKED
    assert result.reasons == ("Test registry mismatch",)


def test_missing_fault_coverage(setup):
    data = setup(full=True)
    complete(data)

    assert data["plan"].full_suite
    assert evaluate(data).state is State.BLOCKED


def test_running(setup):
    data = setup()

    data["store"].claim_next(snapshot=data["snapshot"])

    assert evaluate(data).state is State.BLOCKED


def test_infrastructure_failure(setup):
    data = setup()
    complete(data, ScheduleState.ERROR)

    assert evaluate(data).state is State.BLOCKED
