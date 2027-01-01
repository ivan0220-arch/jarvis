import pytest

from dataclasses import replace

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.root_cause import (
    RootCauseHypothesis, RootCauseError,
)
from development_manager.knowledge.root_cause_evidence import (
    RootCauseEvidence as Evidence,
    EvidenceKind as Kind,
)
from development_manager.knowledge.root_cause_review import (
    RootCauseReviewer as Reviewer,
    RootCauseDecision as Decision,
)
from development_manager.tests.test_error_record import record

OWNER = object()


@pytest.fixture
def env(tmp_path):
    store = ErrorRegistry(tmp_path / "errors.sqlite3", create=True)
    error = store.register(record())

    item = RootCauseHypothesis(
        error.error_id, "Possible configuration error"
    )

    materials = tuple(
        (Evidence.capture(item, Kind.CONTROLLED_TEST, data), data)
        for data in (b"Report A", b"Report B")
    )

    item = replace(
        item, evidence_digests=tuple(e.digest for e, _ in materials)
    )

    reviewer = Reviewer(
        store, owner_authorizer=lambda owner: owner is OWNER
    )

    return reviewer, item, materials


@pytest.mark.parametrize("accept,expected", [
    (True, Decision.ACCEPTED),
    (False, Decision.REJECTED),
])
def test_owner_decision(env, accept, expected):
    reviewer, item, materials = env
    digest = reviewer.prepare(item, materials)
    result = reviewer.decide(
        item, materials, digest,
        owner_context=OWNER, accept=accept,
    )
    assert result.decision is expected
    assert result.review_digest == digest


def test_unauthorized_owner(env):
    reviewer, item, materials = env
    with pytest.raises(PermissionError):
        reviewer.decide(
            item, materials, reviewer.prepare(item, materials),
            owner_context=object(), accept=True,
        )


def test_nonboolean_authorizer(env):
    reviewer, item, materials = env
    reviewer = Reviewer(
        reviewer._registry, owner_authorizer=lambda _: 1
    )

    with pytest.raises(PermissionError):
        reviewer.decide(
            item, materials, reviewer.prepare(item, materials),
            owner_context=OWNER, accept=True,
        )

def test_missing_evidence(env):
    reviewer, item, materials = env
    with pytest.raises(RootCauseError):
        reviewer.prepare(item, materials[:1])


def test_duplicate_evidence(env):
    reviewer, item, materials = env
    with pytest.raises(RootCauseError):
        reviewer.prepare(item, materials + materials[:1])


def test_modified_evidence(env):
    reviewer, item, materials = env
    changed = ((materials[0][0], b"Modified"), materials[1])
    with pytest.raises(RootCauseError):
        reviewer.prepare(item, changed)


def test_changed_explanation(env):
    reviewer, item, materials = env
    digest = reviewer.prepare(item, materials)

    with pytest.raises(RootCauseError):
        reviewer.decide(
            replace(item, explanation="Different cause"),
            materials, digest,
            owner_context=OWNER, accept=True,
        )


def test_unknown_error(env):
    reviewer, item, materials = env
    with pytest.raises(RootCauseError):
        reviewer.prepare(
            replace(item, error_id="0" * 32), materials
        )


def test_invalid_decision(env):
    reviewer, item, materials = env
    with pytest.raises(TypeError):
        reviewer.decide(
            item, materials, reviewer.prepare(item, materials),
            owner_context=OWNER, accept="yes",
        )


def test_stable_digest(env):
    reviewer, item, materials = env
    assert reviewer.prepare(item, materials) == reviewer.prepare(
        item, tuple(reversed(materials))
    )


def test_wrong_digest(env):
    reviewer, item, materials = env
    with pytest.raises(RootCauseError):
        reviewer.decide(
            item, materials, "0" * 64,
            owner_context=OWNER, accept=True,
        )
