from dataclasses import replace

import pytest

from development_manager.execution.testing_release_quality import (
    ReleaseQualityGate as Gate,
)
from development_manager.execution.testing_profiles import (
    TestProfile as Profile,
    TestProfileRegistry as Profiles,
)
from development_manager.execution.testing_impact import TestingImpactReport
from development_manager.execution.testing_selector import (
    TestSelector as Selector,
)
from development_manager.execution.testing_scheduler import (
    TestScheduler as Scheduler,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.tests.test_testing_fault_coverage import (
    context, OWNER, complete,
)
from development_manager.tests.test_testing_performance_gate import (
    env as performance_env,
)


@pytest.mark.parametrize("failed", [False, True])
def test_full_quality_gate(tmp_path, performance_env, failed):
    original, registry, catalog, snapshot = context()

    profiles = Profiles(registry, tuple(
        Profile(
            path=item.path,
            sha256=item.sha256,
            platform=item.platform,
            category=item.category,
            timeout_seconds=item.timeout_seconds,
        )
        for item in original.files
    ))

    paths = tuple(item.path for item in original.files)

    impact = TestingImpactReport(
        registry_digest=registry.digest,
        changed_modules=("jarvis.example",),
        affected_modules=("jarvis.example",),
        related_files=paths,
        required_files=paths,
        full_suite_reasons=("Critical component changed",),
        catalog_complete=True,
    )

    platforms = (original.files[0].platform,)

    plan = Selector(registry, profiles, catalog).select(
        impact, available_platforms=platforms,
    )

    schedule = Scheduler().build(plan)

    store = Store(
        tmp_path / "schedule.sqlite3",
        schedule,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    store.approve(
        snapshot.bind(schedule),
        snapshot=snapshot,
        owner_context=OWNER,
    )

    for index in range(len(schedule.tasks)):
        state = State.FAILED if failed and index == 0 else State.PASSED
        complete((plan, store, snapshot), state)

    performance_store, policy, report = performance_env

    timing = replace(
        report.timing, source_digest=snapshot.digest
    )

    report = replace(
        report, timing=timing,
        performance_result=performance_store.evaluate(
            policy.baseline_digest, timing
        ),
    )

    result = Gate.evaluate(
        plan, store, snapshot,
        registry=registry,
        profiles=profiles,
        catalog=catalog,
        impact=impact,
        available_platforms=platforms,
        expected_source_digest=snapshot.digest,
        performance_store=performance_store,
        performance_policy=policy,
        performance_report=report,
        expected_policy_digest=policy.digest,
    )

    assert result.successful is (not failed)

    if not failed:
        assert result.testing.fault_verified
        assert result.testing.regression.full_regression_passed
        print("FULL QUALITY GATE VERIFIED")
    else:
        print("FAILED FULL REGRESSION BLOCKED")
