import pytest

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.experience_admission import ExperienceAdmission
from development_manager.knowledge.experience_record import (
    ExperienceOutcome, ExperienceError,
)
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.knowledge.failure_fingerprint import FailureFingerprint

from development_manager.tests.test_correction_validation_service import (
    env, store_env, environment,
)

OWNER = object()


@pytest.fixture
def admission_env(tmp_path, store_env):
    service, proposal, data = environment(tmp_path, store_env)

    admission = ExperienceAdmission(
        store_env[3], service._corrections,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    return admission, proposal, data, store_env[3]


def test_approved_experience(admission_env):
    admission, proposal, data, registry = admission_env

    plan = admission.prepare(proposal.correction_id, **data)

    result = admission.admit(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    error = registry.get(proposal.error_id)
    fingerprint = FailureFingerprint.build(error)

    assert result.outcome is ExperienceOutcome.APPROVED_CORRECTION
    assert result.owner_review_digest == plan.digest
    assert result.correction_digest == proposal.digest
    assert result.family_digest == fingerprint.family_digest
    assert result.exact_digest == fingerprint.exact_digest


def test_stable_admission(admission_env):
    admission, proposal, data, _ = admission_env

    assert admission.prepare(proposal.correction_id, **data) == (
        admission.prepare(proposal.correction_id, **data)
    )


def test_unauthorized(admission_env):
    admission, proposal, data, _ = admission_env

    with pytest.raises(PermissionError):
        admission.admit(
            proposal.correction_id, "0" * 64,
            owner_context=object(), **data,
        )


def test_wrong_digest(admission_env):
    admission, proposal, data, _ = admission_env

    with pytest.raises(ExperienceError):
        admission.admit(
            proposal.correction_id, "0" * 64,
            owner_context=OWNER, **data,
        )


def test_unknown_correction(admission_env):
    admission, _, data, _ = admission_env

    with pytest.raises(ExperienceError):
        admission.prepare("0" * 32, **data)

def test_failed_regression(tmp_path, store_env):
    service, proposal, data = environment(
        tmp_path, store_env, failed=True
    )

    admission = ExperienceAdmission(
        store_env[3], service._corrections,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    with pytest.raises(CorrectionError):
        admission.prepare(proposal.correction_id, **data)


def test_wrong_reproduction_test(admission_env):
    admission, proposal, data, _ = admission_env
    data["expected_node_id"] = "tests/unknown.py::test_unknown"

    with pytest.raises(CorrectionError):
        admission.prepare(proposal.correction_id, **data)


def test_nonboolean_authorizer(admission_env):
    admission, proposal, data, registry = admission_env

    rejected = ExperienceAdmission(
        registry, admission._corrections,
        owner_authorizer=lambda _: 1,
    )

    with pytest.raises(PermissionError):
        rejected.admit(
            proposal.correction_id, "0" * 64,
            owner_context=OWNER, **data,
        )


def test_missing_error(admission_env, tmp_path):
    admission, proposal, data, _ = admission_env

    empty = ErrorRegistry(
        tmp_path / "empty_errors.sqlite3", create=True
    )

    rejected = ExperienceAdmission(
        empty, admission._corrections,
        owner_authorizer=lambda _: True,
    )

    with pytest.raises(ExperienceError):
        rejected.prepare(proposal.correction_id, **data)
