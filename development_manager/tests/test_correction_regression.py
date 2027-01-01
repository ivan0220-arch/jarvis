import pytest

from dataclasses import replace

from development_manager.execution.testing_profiles import (
    TestProfile as Profile,
    TestProfileRegistry as Profiles,
)
from development_manager.execution.testing_impact import (
    TestingImpactReport as Impact,
)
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
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.knowledge.correction_regression import (
    CorrectionRegressionAdapter as Adapter,
)
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.tests.test_testing_fault_coverage import (
    context, OWNER, complete,
)
from development_manager.tests.test_correction_proposal import proposal


def environment(tmp_path, failed=False, approved=True):
    original, registry, catalog, source = context()

    profiles = Profiles(registry, tuple(
        Profile(
            path=item.path, sha256=item.sha256,
            platform=item.platform, category=item.category,
            timeout_seconds=item.timeout_seconds,
        )
        for item in original.files
    ))

    paths = tuple(item.path for item in original.files)

    impact = Impact(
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
        impact, available_platforms=platforms
    )

    baseline = Snapshot({
        **dict(source.files), "jarvis/example.py": b"value = 0"
    })
    candidate = Snapshot({
        **dict(source.files), "jarvis/example.py": b"value = 42"
    })

    item = replace(
        proposal(),
        baseline_digest=Artifact.digest(baseline),
        candidate_digest=Artifact.digest(candidate),
    )

    schedule = Scheduler().build(plan)

    store = Store(
        tmp_path / "regression.sqlite3", schedule, create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            candidate.bind(schedule),
            snapshot=candidate,
            owner_context=OWNER,
        )

        for index in range(len(schedule.tasks)):
            state = State.FAILED if failed and index == 0 else State.PASSED
            complete((plan, store, candidate), state)

    return dict(
        proposal=item, baseline=baseline, candidate=candidate,
        plan=plan, store=store, registry=registry,
        profiles=profiles, catalog=catalog, impact=impact,
        available_platforms=platforms,
        environment_digest="a" * 64,
    )


def test_full_regression(tmp_path):
    env = environment(tmp_path)
    result = Adapter.evaluate(**env)

    assert result.state.value == "passed"
    assert result.check_digest == env["plan"].digest


def test_failed_regression(tmp_path):
    with pytest.raises(CorrectionError):
        Adapter.evaluate(**environment(tmp_path, failed=True))


def test_unapproved(tmp_path):
    with pytest.raises(CorrectionError):
        Adapter.evaluate(**environment(tmp_path, approved=False))


def test_partial_regression(tmp_path):
    env = environment(tmp_path)
    env["plan"] = replace(env["plan"], full_suite=False)

    with pytest.raises(CorrectionError):
        Adapter.evaluate(**env)

def test_changed_test(tmp_path):
    env = environment(tmp_path)
    files = dict(env["candidate"].files)
    path = env["registry"].records[0].path
    files[path] = b"def test_changed(): pass\n"

    with pytest.raises(CorrectionError):
        Adapter.verify_test_integrity(
            env["baseline"], Snapshot(files), env["registry"]
        )


def test_added_test_helper(tmp_path):
    env = environment(tmp_path)
    files = dict(env["candidate"].files)
    files["jarvis/tests/helper.py"] = b"# Added helper"

    with pytest.raises(CorrectionError):
        Adapter.verify_test_integrity(
            env["baseline"], Snapshot(files), env["registry"]
        )


def test_changed_baseline_test(tmp_path):
    env = environment(tmp_path)
    files = dict(env["baseline"].files)
    files[env["registry"].records[0].path] = b"# Changed baseline"

    with pytest.raises(CorrectionError):
        Adapter.verify_test_integrity(
            Snapshot(files), env["candidate"], env["registry"]
        )


def test_valid_test_integrity(tmp_path):
    env = environment(tmp_path)

    assert Adapter.verify_test_integrity(
        env["baseline"], env["candidate"], env["registry"]
    )
