from dataclasses import replace

import pytest

from development_manager.execution.testing_regression import (
    RegressionManager as Manager,
)
from development_manager.execution.testing_regression_policy import (
    RegressionPolicyError,
)
from development_manager.execution.testing_scheduler import (
    TestScheduler as Scheduler,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_regression_policy import (
    env as policy_env,
    PATH, OTHER, CONTENT,
)
from development_manager.tests.test_testing_regression import (
    OWNER, complete,
)


def prepare(tmp_path, policy_env, full_suite=False):
    plan, impact, registry, catalog, second = policy_env

    if full_suite:
        plan = replace(
            plan, full_suite=True,
            files=plan.files + (second,),
        )

    scheduled = Scheduler().build(plan)
    source = Snapshot({PATH: CONTENT, OTHER: CONTENT})

    store = Store(
        tmp_path / "schedule.sqlite3",
        scheduled,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    store.approve(
        source.bind(scheduled),
        owner_context=OWNER,
        snapshot=source,
    )

    context = {
        "impact": impact,
        "registry": registry,
        "catalog": catalog,
    }

    return (plan, store, source), context


@pytest.mark.parametrize("full_suite", [True, False])
def test_verified_success(tmp_path, policy_env, full_suite):
    env, context = prepare(tmp_path, policy_env, full_suite)

    for _ in env[0].files:
        complete(env)

    report = Manager.evaluate_verified(*env, **context)

    assert report.coverage_verified
    assert report.verified_successful
    assert report.full_regression_passed == full_suite
    assert len(report.coverage_digest) == 64


def test_pending_not_successful(tmp_path, policy_env):
    env, context = prepare(tmp_path, policy_env, True)

    complete(env)

    report = Manager.evaluate_verified(*env, **context)

    assert report.coverage_verified
    assert not report.verified_successful
    assert not report.full_regression_passed


def test_required_full_blocks_targeted(tmp_path, policy_env):
    env, context = prepare(tmp_path, policy_env)

    complete(env)

    with pytest.raises(RegressionPolicyError):
        Manager.evaluate_verified(
            *env, **context, force_full=True
        )


def test_verified_report_survives_restart(tmp_path, policy_env):
    env, context = prepare(tmp_path, policy_env, True)
    plan, store, source = env

    complete(env)
    complete(env)

    original = Manager.evaluate_verified(*env, **context)

    restored = Store(
        tmp_path / "schedule.sqlite3",
        store.schedule,
    )

    report = Manager.evaluate_verified(
        plan, restored, source, **context
    )

    assert report == original
    assert report.full_regression_passed
