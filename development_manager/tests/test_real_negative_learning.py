import sys
import hashlib
from dataclasses import replace

import pytest

from development_manager.execution.testing_source_snapshot import TestSourceSnapshot as Snapshot
from development_manager.execution.testing_profiles import TestPlatform as Platform
from development_manager.execution.testing_schedule_store import TestScheduleStore as ScheduleStore, ScheduleState
from development_manager.execution.testing_linux_executor import LinuxTestExecutor
from development_manager.execution.testing_report import TestReportBuilder

from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.execution.queued_pytest_backend import QueuedPytestBackend

from development_manager.tests.test_testing_source_snapshot import schedule
from development_manager.tests.test_autonomous_repair import (
    PATH, REVISION, make_request, ProbeGenerator,
)

from development_manager.knowledge.error_record import ErrorRecord
from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.root_cause import RootCauseHypothesis
from development_manager.knowledge.root_cause_evidence import RootCauseEvidence, EvidenceKind
from development_manager.knowledge.root_cause_store import RootCauseStore
from development_manager.knowledge.correction_manager import CorrectionManager
from development_manager.knowledge.correction_snapshot import CorrectionSnapshotArtifact as Artifact
from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.experience_admission import ExperienceAdmission
from development_manager.knowledge.experience_store import ExperienceStore

OWNER = object()
TEST = "jarvis/tests/test_learning.py"
NODE = TEST + "::test_value"

TEST_CONTENT = b"""
from pathlib import Path
import runpy

def test_value():
    path = Path(__file__).resolve().parents[1] / "example.py"
    assert runpy.run_path(str(path))["value"]() == 42
"""


def authorize(context):
    return context is OWNER


def snapshot(value):
    return Snapshot({
        PATH: f"def value():\n    return {value}\n".encode(),
        TEST: TEST_CONTENT,
    })

def worker(tmp_path, name, source):
    suite = LinuxPytestSuite(
        REVISION, dict(source.files), (TEST,)
    )

    queue = LinuxWorkerQueueStore(
        tmp_path / (name + "_queue.sqlite3"), create=True
    )

    runtime = LinuxWorkerRuntime(
        queue,
        RuntimeInstanceLock(tmp_path / (name + ".lock")),
        pytest_suite=suite,
        poll_interval=0.1,
    )

    return suite, queue, runtime


async def execute(tmp_path, name, source):
    original = schedule(TEST_CONTENT)
    task = replace(
        original.tasks[0],
        path=TEST,
        platform=Platform.LINUX,
        node_ids=(NODE,),
    )

    plan = replace(original, tasks=(task,))

    store = ScheduleStore(
        tmp_path / (name + "_schedule.sqlite3"),
        plan, create=True,
        owner_authorizer=authorize,
    )

    store.approve(
        source.bind(plan),
        snapshot=source,
        owner_context=OWNER,
    )

    suite, queue, runtime = worker(tmp_path, name, source)

    await runtime.start()

    try:
        executor = LinuxTestExecutor(
            store, source, runtime, suite
        )
        await executor.run_next()

    finally:
        await runtime.stop()

    assert store.snapshot()[0].state is ScheduleState.FAILED

    return store

@pytest.mark.skipif(sys.platform != "win32", reason="Windows WSL required")
async def test_real_negative_learning(tmp_path):
    baseline = snapshot(1)
    failed = snapshot(41)

    baseline_store = await execute(tmp_path, "original", baseline)
    failed_store = await execute(tmp_path, "failed", failed)

    print("REAL ORIGINAL AND CANDIDATE FAILURES CONFIRMED")

    errors = ErrorRegistry(tmp_path / "errors.sqlite3", create=True)

    error = errors.register(ErrorRecord(
        task_id=make_request().task_id,
        domain="software",
        component="jarvis.example",
        error_code="LOGIC_ERROR",
        summary="Incorrect return value",
    ))

    causes = RootCauseStore(
        tmp_path / "causes.sqlite3", errors,
        owner_authorizer=authorize, create=True,
    )

    hypothesis = RootCauseHypothesis(
        error.error_id, "Function returns an incorrect value"
    )

    raw = TestReportBuilder.build(baseline_store, baseline).serialize()

    evidence = RootCauseEvidence.capture(
        hypothesis, EvidenceKind.CONTROLLED_TEST, raw
    )

    hypothesis = replace(
        hypothesis, evidence_digests=(evidence.digest,)
    )

    materials = ((evidence, raw),)

    causes.register(
        hypothesis, materials, causes.prepare(hypothesis, materials),
        owner_context=OWNER, accept=True,
    )

    manager = CorrectionManager(errors, causes)

    old, new = Artifact.encode(baseline), Artifact.encode(failed)

    proposal = manager.create(
        error.error_id, hypothesis.hypothesis_id,
        baseline=old, candidate=new,
        description="Change return value",
        expected_result="Value equals 42",
    )

    corrections = CorrectionStore(
        tmp_path / "corrections.sqlite3", manager, create=True
    )
    corrections.register(proposal, baseline=old, candidate=new)

    admission = ExperienceAdmission(
        errors, corrections, owner_authorizer=authorize
    )

    experiences = ExperienceStore(
        tmp_path / "experience.sqlite3", admission, create=True
    )

    from development_manager.execution.sandbox_pytest_program import PYTEST_IMAGE
    from development_manager.knowledge.experience_record import ExperienceOutcome

    context = dict(
        baseline_store=baseline_store,
        baseline=baseline,
        candidate_store=failed_store,
        candidate=failed,
        expected_node_id=NODE,
        environment_digest=hashlib.sha256(
            PYTEST_IMAGE.encode()
        ).hexdigest(),
    )

    plan = admission.prepare_failed(proposal.correction_id, **context)

    learned = experiences.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER,
        failed_attempt=True, **context,
    )

    assert learned.outcome is ExperienceOutcome.FAILED_ATTEMPT

    errors = ErrorRegistry(tmp_path / "errors.sqlite3")

    causes = RootCauseStore(
        tmp_path / "causes.sqlite3", errors,
        owner_authorizer=authorize,
    )

    manager = CorrectionManager(errors, causes)

    corrections = CorrectionStore(
        tmp_path / "corrections.sqlite3", manager
    )

    admission = ExperienceAdmission(
        errors, corrections, owner_authorizer=authorize
    )

    experiences = ExperienceStore(
        tmp_path / "experience.sqlite3", admission
    )

    assert experiences.get(learned.experience_id) == learned

    print("REAL NEGATIVE EXPERIENCE RESTORED")

    from development_manager.knowledge.experience_retrieval import ExperienceRetrievalManager
    from development_manager.knowledge.prevention_engine import PreventionEngine
    from development_manager.knowledge.learning_activity import LearningActivityJournal
    from development_manager.knowledge.repair_learning_guard import RepairLearningGuard
    from development_manager.execution.autonomous_repair import AutonomousRepairService, RepairState
    from development_manager.execution.change_review import ChangeReviewService
    from development_manager.execution.automatic_testing import AutomaticTestingService

    retrieval = ExperienceRetrievalManager(
        errors, corrections, experiences
    )

    activity = LearningActivityJournal(
        tmp_path / "activity.sqlite3",
        PreventionEngine(retrieval), create=True,
    )

    suite, queue, runtime = worker(tmp_path, "repair", baseline)

    guard = RepairLearningGuard(suite, errors, activity)

    reviewer = ChangeReviewService(
        AutomaticTestingService(QueuedPytestBackend(runtime, suite))
    )

    await runtime.start()

    try:
        service = AutonomousRepairService(
            ProbeGenerator([41]), reviewer, learning_guard=guard
        )

        rejected = await service.run(
            make_request(),
            baseline_revision=REVISION,
            learning_error_id=error.error_id,
        )

        assert rejected.state is RepairState.BLOCKED
        assert rejected.attempts[-1].state == "experience_blocked"
        assert queue.summary().finished == 0

        print("KNOWN FAILED CANDIDATE BLOCKED")

        service = AutonomousRepairService(
            ProbeGenerator([42]), reviewer, learning_guard=guard
        )

        accepted = await service.run(
            make_request(),
            baseline_revision=REVISION,
            learning_error_id=error.error_id,
        )

        assert accepted.state is RepairState.READY_FOR_OWNER
        assert queue.summary().passed == 1

        print("NEW CANDIDATE PASSED REAL PYTEST")

    finally:
        await runtime.stop()

    assert activity.metrics().known_failures == 1

    print("REAL NEGATIVE LEARNING LIFECYCLE OK")
