from dataclasses import replace

import pytest

from development_manager.execution.testing_performance import PerformanceSample
from development_manager.execution.testing_performance_budget import (
    PerformanceBudget as Budget,
    PerformanceEvaluator as Evaluator,
    PerformanceState as State,
)
from development_manager.execution.testing_profiles import TestPlatform as Platform


def sample(values):
    return PerformanceSample(
        workload_digest="a" * 64,
        source_digest="b" * 64,
        environment_digest="c" * 64,
        platform=Platform.WINDOWS,
        measurements=tuple(values),
    )


def test_stable_performance():
    baseline = sample((1, 1, 1))
    current = sample((1.1, 1.2, 1.1))

    result = Evaluator.compare(
        baseline, current, Budget(2, 5)
    )

    assert result.successful
    assert result.state == State.PASSED


@pytest.mark.parametrize("before,after,reason", [
    ((1, 1, 1), (1.3, 1.3, 1.3), "Performance regression detected"),
    ((1.9, 1.9, 1.9), (2.1, 2.1, 2.1), "Median limit exceeded"),
    ((1, 1, 1), (1, 1, 6), "Peak limit exceeded"),
])
def test_performance_regression(before, after, reason):
    result = Evaluator.compare(
        sample(before), sample(after), Budget(2, 5)
    )

    assert result.state == State.REGRESSION
    assert reason in result.reasons


def test_new_source_version():
    baseline = sample((1, 1, 1))
    current = replace(
        baseline, source_digest="d" * 64
    )

    assert Evaluator.compare(
        baseline, current, Budget(2, 5)
    ).successful


@pytest.mark.parametrize("change", [
    {"environment_digest": "d" * 64},
    {"workload_digest": "e" * 64},
    {"platform": Platform.LINUX},
])
def test_incomparable(change):
    baseline = sample((1, 1, 1))
    current = replace(baseline, **change)

    result = Evaluator.compare(
        baseline, current, Budget(2, 5)
    )

    assert result.state == State.INCOMPARABLE


@pytest.mark.parametrize("values", [(1, 1), (0, 0, 0)])
def test_insufficient_measurements(values):
    result = Evaluator.compare(
        sample(values),
        sample((1, 1, 1)),
        Budget(2, 5),
    )

    assert result.state == State.INSUFFICIENT


@pytest.mark.parametrize("limits", [
    (0, 5),
    (2, 1),
    (True, 5),
    (float("inf"), 5),
])
def test_invalid_budget(limits):
    with pytest.raises(ValueError):
        Budget(*limits)
