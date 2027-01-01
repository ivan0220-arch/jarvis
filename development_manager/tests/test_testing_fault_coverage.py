import json

from dataclasses import replace

import pytest

from development_manager.execution.testing_fault_coverage import (
    PREFIX,
    FAULT_SCENARIOS,
    FaultTestPolicy as Policy,
    FaultTestManager as Manager,
    FaultCoverageError,
)
from development_manager.execution.testing_registry import TestRegistry as Registry
from development_manager.execution.testing_catalog import CollectedTestCatalog
from development_manager.execution.testing_selector import TestSelectionPlan as Plan
from development_manager.execution.testing_scheduler import TestScheduler as Scheduler
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_source_snapshot import schedule
from development_manager.tests.test_testing_regression import OWNER, complete


def context(omit=False):
    files = {}
    nodes = {}

    for module, name in FAULT_SCENARIOS:
        path = PREFIX + "test_" + module + ".py"

        files[path] = files.get(path, b"") + (
            f"def {name}():\n    assert True\n\n".encode()
        )

        nodes.setdefault(path, []).append(path + "::" + name)

    registry = Registry("a" * 40, files)

    tasks = tuple(
        replace(
            schedule(content).tasks[0],
            path=path,
            node_ids=tuple(nodes[path]),
        )
        for path, content in sorted(files.items())
    )

    cases = [
        {"path": task.path, "sha256": task.sha256, "node_id": node}
        for task in tasks for node in task.node_ids
    ]

    if omit:
        cases.pop()

    catalog = CollectedTestCatalog(registry, json.dumps({
        "version": 1,
        "registry_digest": registry.digest,
        "snapshot_revision": registry.revision,
        "case_count": len(cases),
        "cases": cases,
    }).encode())

    plan = Plan(
        registry_digest=registry.digest,
        profiles_digest="b" * 64,
        catalog_digest=catalog.digest,
        full_suite=True,
        files=tasks,
        blockers=(),
    )

    return plan, registry, catalog, Snapshot(files)


def test_complete_coverage():
    plan, registry, catalog, _ = context()

    coverage = Policy.validate_plan(plan, registry, catalog)

    assert coverage.scenario_count == 12


def test_missing_scenario():
    plan, registry, catalog, _ = context(omit=True)

    with pytest.raises(FaultCoverageError):
        Policy.resolve(registry, catalog)


def test_missing_file():
    plan, registry, catalog, _ = context()

    altered = replace(plan, files=plan.files[:-1])

    with pytest.raises(FaultCoverageError):
        Policy.validate_plan(altered, registry, catalog)


def test_missing_selected_case():
    plan, registry, catalog, _ = context()

    first = replace(plan.files[0], node_ids=())

    altered = replace(
        plan, files=(first,) + plan.files[1:]
    )

    with pytest.raises(FaultCoverageError):
        Policy.validate_plan(altered, registry, catalog)


@pytest.mark.parametrize("approved,failed,expected", [
    (True, False, True),
    (True, True, False),
    (False, False, False),
])
def test_fault_report(tmp_path, approved, failed, expected):
    plan, registry, catalog, source = context()

    scheduled = Scheduler().build(plan)

    store = Store(
        tmp_path / "faults.sqlite3",
        scheduled,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            source.bind(scheduled),
            snapshot=source,
            owner_context=OWNER,
        )

        for index in range(len(scheduled.tasks)):
            state = State.FAILED if failed and index == 0 else State.PASSED

            complete((plan, store, source), state)

    report = Manager.evaluate(
        plan, store, source, registry, catalog
    )

    assert report.successful is expected
