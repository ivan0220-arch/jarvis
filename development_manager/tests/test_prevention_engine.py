import pytest

from dataclasses import replace
from uuid import uuid4

from development_manager.knowledge.prevention_engine import (
    PreventionEngine as Engine,
    PreventionState as State,
)
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)

from development_manager.tests.test_experience_retrieval import (
    env, store_env, admission_env,
    memory, save, negative, save_negative,
    search_manager, original,
)


def assess(memory, **options):
    data = memory[3]

    arguments = dict(
        error=original(memory),
        baseline=Artifact.encode(data["baseline"]),
        candidate=Artifact.encode(data["candidate"]),
    )

    arguments.update(options)

    return Engine(search_manager(memory)).assess(**arguments)


def test_no_experience(memory):
    result = assess(memory)

    assert result.state is State.NO_EXPERIENCE
    assert not result.requires_owner_review


def test_previous_success(memory):
    save(memory)
    result = assess(memory)

    assert result.state is State.REVALIDATION_REQUIRED


def test_previous_failure(negative):
    save_negative(negative)
    result = assess(negative)

    assert result.state is State.KNOWN_FAILURE
    assert result.requires_owner_review


def test_conflicting_experience(negative, admission_env):
    save_negative(negative)

    store, admission, proposal, _ = negative
    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    from development_manager.tests.test_experience_admission import OWNER

    store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    result = assess(negative)

    assert result.state is State.CONFLICTING_EXPERIENCE
    assert result.requires_owner_review

def test_different_candidate(memory):
    save(memory)
    result = assess(memory, candidate=b"New correction")

    assert result.state is State.RELATED_EXPERIENCE


def test_similar_error(memory):
    save(memory)

    changed = replace(
        original(memory),
        error_id=uuid4().hex,
        summary="Similar but different failure",
    )

    result = assess(memory, error=changed)

    assert result.state is State.RELATED_EXPERIENCE


@pytest.mark.parametrize("candidate", [
    b"", "invalid", b"x" * (8 * 1024 * 1024 + 1),
])
def test_invalid_artifact(memory, candidate):
    with pytest.raises(ValueError):
        assess(memory, candidate=candidate)


def test_unchanged_candidate(memory):
    baseline = Artifact.encode(memory[3]["baseline"])

    with pytest.raises(ValueError):
        assess(memory, baseline=baseline, candidate=baseline)


def test_invalid_error(memory):
    with pytest.raises(TypeError):
        assess(memory, error=None)
