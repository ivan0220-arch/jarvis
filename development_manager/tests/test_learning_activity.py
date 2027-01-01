import pytest
import sqlite3

from contextlib import closing

from development_manager.knowledge.learning_activity import LearningActivityJournal
from development_manager.knowledge.prevention_engine import PreventionEngine
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.knowledge.experience_record import ExperienceError

from development_manager.tests.test_experience_retrieval import (
    env, store_env, admission_env,
    memory, save, negative, save_negative,
    search_manager, original,
)
from development_manager.tests.test_experience_admission import OWNER


def journal(tmp_path, memory, create=True):
    return LearningActivityJournal(
        tmp_path / "activity.sqlite3",
        PreventionEngine(search_manager(memory)),
        create=create,
    )


def assess(log, memory):
    data = memory[3]

    return log.assess(
        original(memory),
        baseline=Artifact.encode(data["baseline"]),
        candidate=Artifact.encode(data["candidate"]),
    )


def test_empty(tmp_path, memory):
    result = journal(tmp_path, memory).metrics()

    assert result.total_assessments == 0
    assert result.retrieval_rate is None


def test_no_experience(tmp_path, memory):
    log = journal(tmp_path, memory)
    assess(log, memory)

    result = log.metrics()

    assert result.total_assessments == 1
    assert result.experience_found == 0
    assert result.retrieval_rate == 0.0


def test_previous_success(tmp_path, memory):
    save(memory)
    log = journal(tmp_path, memory)

    assess(log, memory)

    result = log.metrics()

    assert result.experience_found == 1
    assert result.revalidation_required == 1
    assert result.retrieval_rate == 1.0


def test_known_failure(tmp_path, negative):
    save_negative(negative)
    log = journal(tmp_path, negative)

    assess(log, negative)

    result = log.metrics()
    assert result.known_failures == 1
    assert result.owner_reviews_required == 1

def test_conflicts(tmp_path, negative, admission_env):
    save_negative(negative)
    store, admission, proposal, _ = negative

    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    log = journal(tmp_path, negative)
    assess(log, negative)

    result = log.metrics()

    assert result.conflicting_experience == 1
    assert result.owner_reviews_required == 1


def test_after_restart(tmp_path, memory):
    log = journal(tmp_path, memory)

    assess(log, memory)
    assess(log, memory)

    restored = journal(tmp_path, memory, create=False)

    assert restored.metrics() == log.metrics()
    assert restored.metrics().total_assessments == 2


def test_invalid_assessment(tmp_path, memory):
    log = journal(tmp_path, memory)

    with pytest.raises(ValueError):
        log.assess(
            original(memory), baseline=b"value", candidate=b""
        )

    assert log.metrics().total_assessments == 0


def test_capacity(tmp_path, memory, monkeypatch):
    log = journal(tmp_path, memory)
    monkeypatch.setattr(LearningActivityJournal, "MAX_EVENTS", 0)

    with pytest.raises(ExperienceError):
        assess(log, memory)


def test_overwrite(tmp_path, memory):
    journal(tmp_path, memory)

    with pytest.raises(FileExistsError):
        journal(tmp_path, memory)


def test_invalid_schema(tmp_path, memory):
    journal(tmp_path, memory)

    with closing(sqlite3.connect(
        tmp_path / "activity.sqlite3"
    )) as conn:
        with conn:
            conn.execute("PRAGMA user_version = 99")

    with pytest.raises(ExperienceError):
        journal(tmp_path, memory, create=False)
