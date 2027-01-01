import json

from dataclasses import replace

import pytest

from development_manager.execution.testing_regression_policy import (
    RegressionPolicy as Policy,
    RegressionPolicyError,
)
from development_manager.execution.testing_registry import (
    TestRegistry as Registry,
)
from development_manager.execution.testing_catalog import CollectedTestCatalog
from development_manager.execution.testing_selector import (
    TestSelectionPlan as Plan,
)
from development_manager.execution.testing_impact import TestingImpactReport
from development_manager.tests.test_testing_source_snapshot import (
    schedule, PATH, CONTENT,
)


OTHER = "tests/test_other.py"


@pytest.fixture
def env():
    registry = Registry(
        "a" * 40,
        {PATH: CONTENT, OTHER: CONTENT},
    )

    first = schedule().tasks[0]
    second = replace(
        first, path=OTHER,
        node_ids=(OTHER + "::test_value",),
    )

    raw = json.dumps({
        "version": 1,
        "registry_digest": registry.digest,
        "snapshot_revision": registry.revision,
        "case_count": 2,
        "cases": [
            {
                "path": item.path,
                "sha256": item.sha256,
                "node_id": item.node_ids[0],
            }
            for item in (first, second)
        ],
    }).encode()

    catalog = CollectedTestCatalog(registry, raw)

    impact = TestingImpactReport(
        registry_digest=registry.digest,
        changed_modules=("jarvis.example",),
        affected_modules=("jarvis.example",),
        related_files=(PATH,),
        required_files=(PATH,),
        full_suite_reasons=(),
        catalog_complete=True,
    )

    plan = Plan(
        registry_digest=registry.digest,
        profiles_digest="b" * 64,
        catalog_digest=catalog.digest,
        full_suite=False,
        files=(first,),
        blockers=(),
    )

    return plan, impact, registry, catalog, second


def test_targeted_allowed(env):
    assert Policy.validate(*env[:4])


def test_forced_full_required(env):
    with pytest.raises(RegressionPolicyError):
        Policy.validate(*env[:4], force_full=True)


def test_full_allowed(env):
    plan, impact, registry, catalog, second = env

    full = replace(
        plan,
        full_suite=True,
        files=plan.files + (second,),
    )

    assert Policy.validate(
        full, impact, registry, catalog,
        force_full=True,
    )


def test_critical_change(env):
    plan, impact, registry, catalog, _ = env

    critical = replace(
        impact,
        full_suite_reasons=("Critical component changed",),
        required_files=(PATH, OTHER),
    )

    with pytest.raises(RegressionPolicyError):
        Policy.validate(plan, critical, registry, catalog)


def test_incomplete_full_regression(env):
    plan, impact, registry, catalog, _ = env

    altered = replace(plan, full_suite=True)

    with pytest.raises(RegressionPolicyError):
        Policy.validate(altered, impact, registry, catalog)


def test_changed_catalog(env):
    plan, impact, registry, catalog, _ = env

    altered = replace(plan, catalog_digest="0" * 64)

    with pytest.raises(RegressionPolicyError):
        Policy.validate(altered, impact, registry, catalog)


def test_changed_test_hash(env):
    plan, impact, registry, catalog, _ = env

    task = replace(plan.files[0], sha256="0" * 64)

    with pytest.raises(RegressionPolicyError):
        Policy.validate(
            replace(plan, files=(task,)),
            impact, registry, catalog,
        )


def test_missing_case(env):
    plan, impact, registry, catalog, _ = env

    task = replace(plan.files[0], node_ids=())

    with pytest.raises(RegressionPolicyError):
        Policy.validate(
            replace(plan, files=(task,)),
            impact, registry, catalog,
        )


def test_incomplete_catalog(env):
    plan, impact, registry, catalog, _ = env

    altered = replace(impact, catalog_complete=False)

    with pytest.raises(RegressionPolicyError):
        Policy.validate(plan, altered, registry, catalog)
