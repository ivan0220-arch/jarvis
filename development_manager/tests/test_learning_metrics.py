import pytest
import sqlite3

from contextlib import closing

from development_manager.knowledge.learning_metrics import LearningMetricsService
from development_manager.knowledge.experience_store import ExperienceStore
from development_manager.knowledge.experience_record import ExperienceError

from development_manager.tests.test_experience_store import (
    env, store_env, admission_env, memory, save,
)
from development_manager.tests.test_negative_experience import (
    negative, save_negative,
)
from development_manager.tests.test_experience_admission import OWNER


def metrics(memory):
    return LearningMetricsService(memory[0]).snapshot()


def test_empty_metrics(memory):
    result = metrics(memory)

    assert result.total_experiences == 0
    assert result.approved_share is None


def test_positive_metrics(memory):
    save(memory)
    result = metrics(memory)

    assert result.total_experiences == 1
    assert result.approved_experiences == 1
    assert result.failed_experiences == 0
    assert result.approved_share == 1.0


def test_negative_metrics(negative):
    save_negative(negative)
    result = metrics(negative)

    assert result.failed_experiences == 1
    assert result.approved_experiences == 0
    assert result.approved_share == 0.0


def test_no_duplicate_count(memory):
    save(memory)
    save(memory)

    assert metrics(memory).total_experiences == 1


def test_mixed_metrics(negative, admission_env):
    save_negative(negative)

    store, admission, proposal, _ = negative
    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    result = metrics(negative)

    assert result.total_experiences == 2
    assert result.unique_errors == 1
    assert result.unique_families == 1
    assert result.unique_corrections == 1
    assert result.conflicting_corrections == 1
    assert result.approved_share == 0.5

def test_metrics_after_restart(memory, tmp_path):
    save(memory)

    restored = ExperienceStore(
        tmp_path / "experience.sqlite3", memory[1]
    )

    assert LearningMetricsService(restored).snapshot() == metrics(memory)


def test_corrupt_metrics_blocked(memory, tmp_path):
    save(memory)

    with closing(sqlite3.connect(
        tmp_path / "experience.sqlite3"
    )) as conn:
        with conn:
            conn.execute(
                "UPDATE experiences SET digest = ?",
                ("0" * 64,),
            )

    with pytest.raises(ExperienceError):
        metrics(memory)
