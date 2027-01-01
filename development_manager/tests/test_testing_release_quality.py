from dataclasses import replace

from development_manager.execution.testing_release_quality import (
    ReleaseQualityGate as Gate,
    ReleaseQualityState as State,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState,
)
from development_manager.tests.test_testing_quality_gate import (
    setup, env, complete,
)
from development_manager.tests.test_testing_performance_gate import (
    env as performance_env,
)


def prepare(
    setup, performance_env, *,
    approved=True, full=False, state=ScheduleState.PASSED,
    extra_files=None,
):
    data = setup(
        approved=approved, full=full, extra_files=extra_files
    )

    if approved:
        complete(data, state)

    store, policy, report = performance_env

    timing = replace(
        report.timing,
        source_digest=data["snapshot"].digest,
    )

    report = replace(
        report,
        timing=timing,
        performance_result=store.evaluate(
            policy.baseline_digest, timing
        ),
    )

    data.update(
        performance_store=store,
        performance_policy=policy,
        performance_report=report,
        expected_policy_digest=policy.digest,
    )

    return data


def test_release_ready(setup, performance_env):
    data = prepare(setup, performance_env)
    result = Gate.evaluate(**data)

    assert result.successful
    assert result.state is State.READY_FOR_OWNER
    assert len(result.digest) == 64

def test_unapproved_release(setup, performance_env):
    data = prepare(
        setup, performance_env, approved=False
    )

    result = Gate.evaluate(**data)

    assert result.state is State.BLOCKED
    assert result.performance is None


def test_failed_release(setup, performance_env):
    data = prepare(
        setup, performance_env,
        state=ScheduleState.FAILED,
    )

    assert Gate.evaluate(**data).state is State.BLOCKED


def test_fault_coverage_required(setup, performance_env):
    data = prepare(setup, performance_env, full=True)

    assert Gate.evaluate(**data).state is State.BLOCKED


def test_wrong_performance_policy(setup, performance_env):
    data = prepare(setup, performance_env)
    data["expected_policy_digest"] = "0" * 64

    assert Gate.evaluate(**data).state is State.BLOCKED


def test_stale_measurements(setup, performance_env):
    data = prepare(setup, performance_env)

    report = data["performance_report"]

    data["performance_report"] = replace(
        report,
        timing=replace(
            report.timing, source_digest="0" * 64
        ),
    )

    assert Gate.evaluate(**data).state is State.BLOCKED

def test_slow_release(setup, performance_env):
    data = prepare(setup, performance_env)
    report = data["performance_report"]
    store = data["performance_store"]

    timing = replace(
        report.timing, measurements=(5.0, 5.0, 5.0)
    )

    data["performance_report"] = replace(
        report,
        timing=timing,
        performance_result=store.evaluate(
            report.baseline_digest, timing
        ),
    )

    result = Gate.evaluate(**data)

    assert result.testing.successful
    assert result.state is State.BLOCKED


def test_stable_report_digest(setup, performance_env):
    data = prepare(setup, performance_env)

    first = Gate.evaluate(**data)
    second = Gate.evaluate(**data)

    assert first.successful
    assert first.digest == second.digest


def test_report_identity_changes(setup, performance_env):
    data = prepare(setup, performance_env)

    first = Gate.evaluate(**data)

    data["expected_policy_digest"] = "0" * 64

    second = Gate.evaluate(**data)

    assert first.successful
    assert not second.successful
    assert first.digest != second.digest
