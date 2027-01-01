import pytest

from dataclasses import replace
from uuid import uuid4

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.experience_retrieval import (
    ExperienceRetrievalManager as Retrieval,
)
from development_manager.knowledge.experience_record import ExperienceError

from development_manager.tests.test_experience_store import (
    env, store_env, admission_env, memory, save,
)
from development_manager.tests.test_negative_experience import (
    negative, save_negative,
)


def search_manager(memory):
    store, admission, _, _ = memory

    return Retrieval(
        admission._registry,
        admission._corrections,
        store,
    )


def original(memory):
    return memory[1]._registry.get(memory[2].error_id)


def test_exact_match(memory):
    item = save(memory)
    result = search_manager(memory).search(original(memory))

    assert len(result.exact) == 1
    assert result.exact[0].experience == item
    assert result.related == ()
    assert result.negative == ()


def test_related_match(memory):
    save(memory)

    changed = replace(
        original(memory),
        error_id=uuid4().hex,
        summary="Similar runtime failure",
    )

    result = search_manager(memory).search(changed)

    assert result.exact == ()
    assert len(result.related) == 1


def test_unknown_error_family(memory):
    save(memory)

    changed = replace(
        original(memory),
        error_id=uuid4().hex,
        error_code="UNKNOWN_FAILURE",
    )

    assert search_manager(memory).search(changed).matches == ()


def test_negative_match(negative):
    item = save_negative(negative)
    result = search_manager(negative).search(original(negative))

    assert len(result.negative) == 1
    assert result.negative[0].experience == item
    assert result.positive == ()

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

    result = search_manager(negative).search(original(negative))

    assert len(result.positive) == 1
    assert len(result.negative) == 1
    assert result.conflicts == (
        (proposal.baseline_digest, proposal.candidate_digest),
    )


def test_missing_error(memory, tmp_path):
    save(memory)
    store, admission, _, _ = memory

    manager = Retrieval(
        ErrorRegistry(tmp_path / "empty_errors.sqlite3", create=True),
        admission._corrections, store,
    )

    with pytest.raises(ExperienceError):
        manager.search(original(memory))


def test_missing_correction(memory, tmp_path):
    save(memory)
    store, admission, _, _ = memory

    empty = CorrectionStore(
        tmp_path / "empty_corrections.sqlite3",
        admission._corrections._manager,
        create=True,
    )

    manager = Retrieval(admission._registry, empty, store)

    with pytest.raises(ExperienceError):
        manager.search(original(memory))


def test_changed_correction(memory, monkeypatch):
    save(memory)
    proposal = memory[2]

    def modified(self, correction_id):
        return replace(proposal, description="Modified correction")

    monkeypatch.setattr(CorrectionStore, "get", modified)

    with pytest.raises(ExperienceError):
        search_manager(memory).search(original(memory))


def test_invalid_error(memory):
    with pytest.raises(TypeError):
        search_manager(memory).search(None)
