from dataclasses import replace

import pytest

from development_manager.tests.test_testing_selector import (
    make_env, full, PATHS,
)
from development_manager.execution.testing_profiles import (
    TestPlatform as Platform,
    TestCategory as Category,
)
from development_manager.execution.testing_scheduler import TestScheduler as Scheduler


@pytest.fixture
def plan():
    selector, impact = make_env()

    return selector.select(
        full(impact),
        available_platforms=(Platform.WINDOWS, Platform.LINUX),
    )


def test_schedule(plan):
    result = Scheduler().build(plan)

    assert len(result.tasks) == 3
    assert result.case_count == 3
    assert result.timeout_budget == 180
    assert result.max_parallel == 1


def test_priority(plan):
    result = Scheduler().build(
        plan, priority_paths=(PATHS[2],)
    )

    assert result.tasks[0].path == PATHS[2]


def test_category_order(plan):
    files = (
        replace(plan.files[0], category=Category.PERFORMANCE),
        replace(plan.files[1], category=Category.RECOVERY),
        plan.files[2],
    )

    result = Scheduler().build(replace(plan, files=files))

    assert result.tasks[0].category is Category.UNIT
    assert result.tasks[-1].category is Category.PERFORMANCE


def test_deterministic_schedule(plan):
    assert Scheduler().build(plan).digest == Scheduler().build(plan).digest


def test_blocked_plan(plan):
    with pytest.raises(ValueError):
        Scheduler().build(replace(plan, blockers=("Blocked",)))


def test_duplicate_tasks(plan):
    with pytest.raises(ValueError):
        Scheduler().build(replace(plan, files=(plan.files[0], plan.files[0])))


def test_unresolved_platform(plan):
    task = replace(plan.files[0], platform=Platform.BOTH)

    with pytest.raises(ValueError):
        Scheduler().build(replace(plan, files=(task,)))


def test_invalid_identity(plan):
    with pytest.raises(ValueError):
        Scheduler().build(replace(plan, catalog_digest="invalid"))


def test_unknown_priority(plan):
    with pytest.raises(ValueError):
        Scheduler().build(plan, priority_paths=("unknown.py",))
