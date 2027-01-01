import pytest

from dataclasses import replace

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.execution.sandbox_diagnostics import SandboxTestDiagnostic

from development_manager.knowledge.correction_reproduction import (
    CorrectionReproductionAdapter as Adapter,
)
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.correction_proposal import CorrectionError

from development_manager.tests.test_testing_source_snapshot import (
    schedule, PATH, CONTENT,
)
from development_manager.tests.test_correction_proposal import proposal

OWNER = object()
NODE = PATH + "::test_value"
TEST_ID = "tests.test_example.test_value"
ENVIRONMENT = "a" * 64


def execution(path, source, state, diagnostics=(), approved=True):
    plan = schedule()

    store = Store(
        path, plan, create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            source.bind(plan),
            snapshot=source,
            owner_context=OWNER,
        )

        record = store.claim_next(snapshot=source)

        store.finish(
            record.position, record.attempt_id, state,
            diagnostics=diagnostics,
        )

    return store


def environment(tmp_path, *, baseline_state=State.FAILED,
                candidate_state=State.PASSED, confirmed=True,
                approved=True):

    baseline = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 0",
    })

    candidate = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 42",
    })

    item = replace(
        proposal(),
        baseline_digest=Artifact.digest(baseline),
        candidate_digest=Artifact.digest(candidate),
    )

    diagnostics = (
        (SandboxTestDiagnostic("failure", TEST_ID),)
        if confirmed and baseline_state is State.FAILED else ()
    )

    first = execution(
        tmp_path / "baseline.sqlite3",
        baseline, baseline_state, diagnostics,
    )

    second = execution(
        tmp_path / "candidate.sqlite3",
        candidate, candidate_state, approved=approved,
    )

    return item, first, baseline, second, candidate

def evaluate(env, node=NODE):
    return Adapter.evaluate(
        *env,
        expected_node_id=node,
        environment_digest=ENVIRONMENT,
    )


def test_confirmed_reproduction(tmp_path):
    baseline, candidate = evaluate(environment(tmp_path))

    assert baseline.state.value == "failed"
    assert candidate.state.value == "passed"
    assert baseline.check_digest == candidate.check_digest


def test_unconfirmed_failure(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path, confirmed=False))


def test_baseline_passed(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path, baseline_state=State.PASSED))


def test_candidate_failed(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path, candidate_state=State.FAILED))


def test_unapproved_execution(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path, approved=False))


def test_wrong_test(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path), node=PATH + "::test_other")


def test_changed_snapshot(tmp_path):
    values = list(environment(tmp_path))

    values[4] = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 99",
    })

    with pytest.raises(CorrectionError):
        evaluate(values)


def test_infrastructure_error(tmp_path):
    with pytest.raises(CorrectionError):
        evaluate(environment(tmp_path, baseline_state=State.ERROR))
