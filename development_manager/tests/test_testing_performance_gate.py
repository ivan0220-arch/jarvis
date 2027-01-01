from dataclasses import replace

import pytest

from development_manager.execution.testing_performance_gate import (
    PerformanceGatePolicy as Policy,
    PerformanceQualityGate as Gate,
)
from development_manager.execution.testing_performance import PerformanceSample
from development_manager.execution.testing_performance_budget import (
    PerformanceBudget,
)
from development_manager.execution.testing_performance_store import (
    PerformanceBaseline,
    PerformanceBaselineStore,
)
from development_manager.execution.testing_performance_manager import (
    PerformanceTestReport,
)
from development_manager.execution.testing_resource_monitor import ResourceSample
from development_manager.execution.testing_resource_budget import (
    ResourceBudget, ResourceEvaluator,
)
from development_manager.execution.testing_profiles import (
    TestPlatform as Platform,
)


@pytest.fixture
def env(tmp_path):
    owner = object()

    store = PerformanceBaselineStore(
        tmp_path / "performance.sqlite3",
        create=True,
        owner_authorizer=lambda context: context is owner,
    )

    sample = PerformanceSample(
        "a" * 64, "b" * 64, "c" * 64,
        Platform.WINDOWS,
        (1.0, 1.0, 1.0),
    )

    baseline = PerformanceBaseline(
        sample, PerformanceBudget(2.0, 3.0)
    )

    store.register(
        baseline, baseline.digest, owner_context=owner,
    )

    budget = ResourceBudget(2.0, 1000, 500)
    policy = Policy(baseline.digest, budget)

    timing = replace(sample, source_digest="d" * 64)

    resources = ResourceSample(
        wall_seconds=1.0,
        cpu_seconds=0.2,
        rss_start=100,
        rss_end=110,
        rss_peak=120,
        observations=3,
    )

    report = PerformanceTestReport(
        baseline_digest=baseline.digest,
        timing=timing,
        resources=resources,
        performance_result=store.evaluate(
            baseline.digest, timing
        ),
        resource_result=ResourceEvaluator.compare(
            resources, budget
        ),
        resource_budget=budget,
    )

    return store, policy, report


def evaluate(env, **changes):
    store, policy, report = env

    arguments = dict(
        store=store,
        policy=policy,
        report=report,
        expected_policy_digest=policy.digest,
        expected_source_digest="d" * 64,
    )

    arguments.update(changes)

    return Gate.evaluate(**arguments)


def test_success(env):
    assert evaluate(env).successful


def test_wrong_policy(env):
    assert not evaluate(
        env, expected_policy_digest="0" * 64
    ).successful

def test_wrong_source(env):
    assert not evaluate(
        env, expected_source_digest="0" * 64
    ).successful


def test_wrong_baseline(env):
    report = replace(
        env[2], baseline_digest="0" * 64
    )

    assert not evaluate(env, report=report).successful


def test_changed_budget(env):
    report = replace(
        env[2], resource_budget=ResourceBudget(5.0, 2000, 500)
    )

    assert not evaluate(env, report=report).successful


def test_forged_performance_result(env):
    original = env[2]

    report = replace(
        original,
        timing=replace(
            original.timing, measurements=(5.0, 5.0, 5.0)
        ),
    )

    assert report.successful
    assert not evaluate(env, report=report).successful


def test_forged_resource_result(env):
    original = env[2]

    report = replace(
        original,
        resources=replace(
            original.resources, rss_peak=2000
        ),
    )

    assert report.successful
    assert not evaluate(env, report=report).successful

def test_real_regression(env):
    store, policy, original = env

    timing = replace(
        original.timing, measurements=(5.0, 5.0, 5.0)
    )

    report = replace(
        original,
        timing=timing,
        performance_result=store.evaluate(
            policy.baseline_digest, timing
        ),
    )

    assert not evaluate(env, report=report).successful


def test_real_resource_limit(env):
    store, policy, original = env

    resources = replace(
        original.resources, rss_peak=2000
    )

    report = replace(
        original,
        resources=resources,
        resource_result=ResourceEvaluator.compare(
            resources, policy.resource_budget
        ),
    )

    assert not evaluate(env, report=report).successful


def test_missing_baseline(env, tmp_path):
    empty = PerformanceBaselineStore(
        tmp_path / "empty.sqlite3", create=True
    )

    assert not evaluate(env, store=empty).successful
