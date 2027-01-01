import pytest

from dataclasses import replace

from development_manager.knowledge.correction_manager import CorrectionManager
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.tests.test_root_cause_store import (
    env, store_env, register,
)

BASELINE = b"value = 0"
CANDIDATE = b"value = 42"


def manager(env):
    return CorrectionManager(env[3], env[0])


def create(env, **options):
    item = env[1]

    arguments = dict(
        baseline=BASELINE,
        candidate=CANDIDATE,
        description="Correct implementation",
        expected_result="Value equals 42",
    )
    arguments.update(options)

    return manager(env).create(
        item.error_id, item.hypothesis_id, **arguments
    )


def test_accepted_cause(store_env):
    register(store_env)
    proposal = create(store_env)

    assert manager(store_env).validate(
        proposal, baseline=BASELINE, candidate=CANDIDATE
    )


def test_unreviewed_cause(store_env):
    with pytest.raises(CorrectionError):
        create(store_env)


def test_rejected_cause(store_env):
    register(store_env, accept=False)

    with pytest.raises(CorrectionError):
        create(store_env)


def test_unchanged_candidate(store_env):
    register(store_env)

    with pytest.raises(CorrectionError):
        create(store_env, candidate=BASELINE)


@pytest.mark.parametrize("candidate", [
    b"", "invalid", b"x" * (8 * 1024 * 1024 + 1),
])
def test_invalid_candidate(store_env, candidate):
    register(store_env)

    with pytest.raises(CorrectionError):
        create(store_env, candidate=candidate)

@pytest.mark.parametrize("baseline,candidate", [
    (b"Different baseline", CANDIDATE),
    (BASELINE, b"Different candidate"),
])
def test_modified_artifact(store_env, baseline, candidate):
    register(store_env)
    proposal = create(store_env)

    with pytest.raises(CorrectionError):
        manager(store_env).validate(
            proposal, baseline=baseline, candidate=candidate
        )


@pytest.mark.parametrize("name,value", [
    ("error_id", "0" * 32),
    ("hypothesis_id", "0" * 32),
    ("review_digest", "0" * 64),
])
def test_modified_binding(store_env, name, value):
    register(store_env)
    proposal = replace(create(store_env), **{name: value})

    with pytest.raises(CorrectionError):
        manager(store_env).validate(
            proposal, baseline=BASELINE, candidate=CANDIDATE
        )
