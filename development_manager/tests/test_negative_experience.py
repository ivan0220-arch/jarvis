import pytest
from dataclasses import replace

from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.execution.sandbox_diagnostics import SandboxTestDiagnostic
from development_manager.knowledge.experience_store import ExperienceStore
from development_manager.knowledge.experience_record import (
    ExperienceOutcome, ExperienceError,
)
from development_manager.knowledge.correction_proposal import CorrectionError

from development_manager.tests.test_experience_admission import (
    env, store_env, admission_env, OWNER,
)
from development_manager.tests.test_correction_validation_service import (
    reproduction,
)


def negative_context(tmp_path, admission_env,
                     state=State.FAILED, confirmed=True):

    admission, proposal, data, _ = admission_env
    baseline_store = data["baseline_store"]
    candidate = data["candidate"]
    node = data["expected_node_id"]

    test_id = node.split("::", 1)[0].removesuffix(".py").replace("/", ".")
    test_id += "." + node.split("::", 1)[1].replace("::", ".")

    diagnostics = (
        (SandboxTestDiagnostic("failure", test_id),)
        if confirmed and state is State.FAILED else ()
    )

    failed_store = reproduction(
        tmp_path / "failed_candidate.sqlite3",
        replace(
            data["regression_plan"],
            full_suite=False,
            files=baseline_store.schedule.tasks,
        ),
        candidate,
        state,
        diagnostics,
    )

    context = dict(
        baseline_store=baseline_store,
        baseline=data["baseline"],
        candidate_store=failed_store,
        candidate=candidate,
        expected_node_id=node,
        environment_digest=data["environment_digest"],
    )

    return admission, proposal, context


@pytest.fixture
def negative(tmp_path, admission_env):
    admission, proposal, context = negative_context(
        tmp_path, admission_env
    )

    store = ExperienceStore(
        tmp_path / "negative.sqlite3", admission, create=True
    )

    return store, admission, proposal, context


def save_negative(env, owner=OWNER):
    store, admission, proposal, context = env
    plan = admission.prepare_failed(proposal.correction_id, **context)

    return store.register(
        proposal.correction_id, plan.digest,
        owner_context=owner, failed_attempt=True, **context,
    )

def test_negative_experience(negative):
    item = save_negative(negative)

    assert item.outcome is ExperienceOutcome.FAILED_ATTEMPT
    assert negative[0].get(item.experience_id) == item


def test_duplicate_failure(negative):
    assert save_negative(negative) == save_negative(negative)
    assert negative[0].count() == 1


def test_negative_restart(negative, tmp_path):
    item = save_negative(negative)

    restored = ExperienceStore(
        tmp_path / "negative.sqlite3", negative[1]
    )

    assert restored.get(item.experience_id) == item


def test_success_and_failure_separate(negative, admission_env):
    failed = save_negative(negative)

    store, admission, proposal, _ = negative
    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    passed = store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    assert passed.outcome is ExperienceOutcome.APPROVED_CORRECTION
    assert passed.experience_id != failed.experience_id
    assert store.count() == 2


def test_unauthorized(negative):
    with pytest.raises(PermissionError):
        save_negative(negative, owner=object())

    assert negative[0].count() == 0

@pytest.mark.parametrize("state", [
    State.ERROR, State.TIMEOUT, State.BLOCKED, State.PASSED,
])
def test_invalid_failure_state(tmp_path, admission_env, state):
    admission, proposal, context = negative_context(
        tmp_path, admission_env, state=state
    )

    with pytest.raises(CorrectionError):
        admission.prepare_failed(proposal.correction_id, **context)


def test_unconfirmed_failure(tmp_path, admission_env):
    admission, proposal, context = negative_context(
        tmp_path, admission_env, confirmed=False
    )

    with pytest.raises(CorrectionError):
        admission.prepare_failed(proposal.correction_id, **context)


def test_wrong_digest(negative):
    store, _, proposal, context = negative

    with pytest.raises(ExperienceError):
        store.register(
            proposal.correction_id, "0" * 64,
            owner_context=OWNER,
            failed_attempt=True, **context,
        )


def test_invalid_mode(negative):
    store, _, proposal, context = negative

    with pytest.raises(TypeError):
        store.register(
            proposal.correction_id, "0" * 64,
            owner_context=OWNER,
            failed_attempt="yes", **context,
        )

def test_search_mixed_experience(negative, admission_env):
    failed = save_negative(negative)

    store, admission, proposal, _ = negative
    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    passed = store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    matches = store.find_family(failed.family_digest)

    assert matches == (passed, failed)

    with pytest.raises(ExperienceError):
        store.find_family(failed.family_digest, limit=1)
