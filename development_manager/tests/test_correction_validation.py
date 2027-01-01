import pytest

from dataclasses import replace

from development_manager.knowledge.correction_validation import (
    CorrectionCheck as Check,
    CorrectionCheckState as State,
    CorrectionValidationPolicy as Policy,
)
from development_manager.tests.test_correction_proposal import proposal


@pytest.fixture
def env():
    item = proposal()

    baseline = Check(
        item.baseline_digest,
        "1" * 64, "2" * 64, "3" * 64,
        State.FAILED,
    )

    candidate = Check(
        item.candidate_digest,
        "1" * 64, "2" * 64, "4" * 64,
        State.PASSED,
    )

    regression = Check(
        item.candidate_digest,
        "1" * 64, "5" * 64, "6" * 64,
        State.PASSED,
    )

    return item, baseline, candidate, regression


def test_success(env):
    result = Policy.evaluate(*env)
    assert result.ready_for_review
    assert result.reasons == ()


@pytest.mark.parametrize("state", [
    State.PASSED, State.ERROR, State.TIMEOUT, State.BLOCKED,
])
def test_failure_not_reproduced(env, state):
    item, baseline, candidate, regression = env

    result = Policy.evaluate(
        item, replace(baseline, state=state), candidate, regression
    )

    assert not result.ready_for_review


@pytest.mark.parametrize("state", [
    State.FAILED, State.ERROR, State.TIMEOUT, State.BLOCKED,
])
def test_candidate_failed(env, state):
    item, baseline, candidate, regression = env

    result = Policy.evaluate(
        item, baseline, replace(candidate, state=state), regression
    )

    assert not result.ready_for_review

@pytest.mark.parametrize("state", [
    State.FAILED, State.ERROR, State.TIMEOUT, State.BLOCKED,
])
def test_regression_failed(env, state):
    item, baseline, candidate, regression = env

    result = Policy.evaluate(
        item, baseline, candidate, replace(regression, state=state)
    )

    assert not result.ready_for_review


@pytest.mark.parametrize("position,name,value", [
    (1, "artifact_digest", "0" * 64),
    (2, "artifact_digest", "0" * 64),
    (3, "environment_digest", "0" * 64),
    (2, "check_digest", "0" * 64),
])
def test_identity_mismatch(env, position, name, value):
    values = list(env)
    values[position] = replace(values[position], **{name: value})
    assert not Policy.evaluate(*values).ready_for_review


def test_invalid_check(env):
    item, baseline, candidate, _ = env

    with pytest.raises(TypeError):
        Policy.evaluate(item, baseline, candidate, None)


def test_invalid_digest(env):
    with pytest.raises(ValueError):
        replace(env[1], report_digest="invalid")
