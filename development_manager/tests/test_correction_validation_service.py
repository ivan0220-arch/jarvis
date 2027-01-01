import pytest
from dataclasses import replace

from development_manager.execution.testing_scheduler import TestScheduler as Scheduler
from development_manager.execution.testing_schedule_store import TestScheduleStore as Store, ScheduleState as State
from development_manager.execution.sandbox_diagnostics import SandboxTestDiagnostic
from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.correction_snapshot import CorrectionSnapshotArtifact as Artifact
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.knowledge.correction_validation_service import CorrectionValidationService
from development_manager.tests.test_correction_manager import env, store_env, register, manager
from development_manager.tests.test_correction_regression import environment as regression_environment

OWNER = object()


def reproduction(path, plan, snapshot, state, diagnostics=()):
    schedule = Scheduler().build(plan)
    store = Store(path, schedule, create=True,
                  owner_authorizer=lambda owner: owner is OWNER)
    store.approve(snapshot.bind(schedule), snapshot=snapshot, owner_context=OWNER)
    record = store.claim_next(snapshot=snapshot)
    store.finish(record.position, record.attempt_id, state, diagnostics=diagnostics)
    return store


def environment(tmp_path, store_env, failed=False):
    data = regression_environment(tmp_path, failed=failed)
    baseline, candidate = data["baseline"], data["candidate"]
    register(store_env)
    executor = manager(store_env)
    cause = store_env[1]
    original, corrected = Artifact.encode(baseline), Artifact.encode(candidate)
    proposal = executor.create(
        cause.error_id, cause.hypothesis_id,
        baseline=original, candidate=corrected,
        description="Correct implementation",
        expected_result="Trusted checks pass",
    )
    corrections = CorrectionStore(tmp_path / "corrections.sqlite3", executor, create=True)
    corrections.register(proposal, baseline=original, candidate=corrected)

    full_plan = data["plan"]
    task = full_plan.files[0]
    node = task.node_ids[0]

    target = replace(task, node_ids=(node,))

    repro_plan = replace(
        full_plan, full_suite=False, files=(target,)
    )

    test_id = (
        task.path.removesuffix(".py").replace("/", ".")
        + "." + node.split("::", 1)[1].replace("::", ".")
    )

    first = reproduction(
        tmp_path / "baseline.sqlite3",
        repro_plan, baseline, State.FAILED,
        (SandboxTestDiagnostic("failure", test_id),),
    )

    second = reproduction(
        tmp_path / "candidate.sqlite3",
        repro_plan, candidate, State.PASSED,
    )

    data.pop("proposal")
    data["regression_plan"] = data.pop("plan")
    data["regression_store"] = data.pop("store")

    data.update(
        baseline_store=first,
        candidate_store=second,
        expected_node_id=node,
    )

    return CorrectionValidationService(corrections), proposal, data


def test_complete_validation(tmp_path, store_env):
    service, proposal, data = environment(tmp_path, store_env)
    report = service.evaluate(proposal.correction_id, **data)

    assert report.ready_for_review
    assert report.correction_digest == proposal.digest


def test_failed_regression(tmp_path, store_env):
    service, proposal, data = environment(
        tmp_path, store_env, failed=True
    )

    with pytest.raises(CorrectionError):
        service.evaluate(proposal.correction_id, **data)


def test_unknown_correction(tmp_path, store_env):
    service, _, data = environment(tmp_path, store_env)

    with pytest.raises(CorrectionError):
        service.evaluate("0" * 32, **data)


def test_missing_reproduction_test(tmp_path, store_env):
    service, proposal, data = environment(tmp_path, store_env)

    data["regression_plan"] = replace(
        data["regression_plan"],
        files=data["regression_plan"].files[1:],
    )

    with pytest.raises(CorrectionError):
        service.evaluate(proposal.correction_id, **data)
