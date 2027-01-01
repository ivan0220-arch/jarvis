import sqlite3
import pytest

from dataclasses import replace
from contextlib import closing

from development_manager.knowledge.correction_store import CorrectionStore
from development_manager.knowledge.correction_proposal import CorrectionError
from development_manager.tests.test_correction_manager import (
    env, store_env, register, manager, create,
    BASELINE, CANDIDATE,
)


@pytest.fixture
def correction_env(tmp_path, store_env):
    register(store_env)
    executor = manager(store_env)
    proposal = create(store_env)

    store = CorrectionStore(
        tmp_path / "corrections.sqlite3",
        executor,
        create=True,
    )

    return store, proposal, executor


def save(env):
    store, proposal, _ = env
    return store.register(
        proposal, baseline=BASELINE, candidate=CANDIDATE
    )


def test_roundtrip(correction_env):
    result = save(correction_env)
    assert correction_env[0].get(result.correction_id) == result


def test_restart(correction_env, tmp_path):
    result = save(correction_env)
    restored = CorrectionStore(
        tmp_path / "corrections.sqlite3", correction_env[2]
    )
    assert restored.get(result.correction_id) == result


def test_duplicate(correction_env):
    assert save(correction_env) == save(correction_env)


def test_conflict(correction_env):
    original = save(correction_env)
    changed = replace(original, description="Another correction")

    with pytest.raises(CorrectionError):
        correction_env[0].register(
            changed, baseline=BASELINE, candidate=CANDIDATE
        )


def test_changed_candidate(correction_env):
    store, proposal, _ = correction_env

    with pytest.raises(CorrectionError):
        store.register(
            proposal, baseline=BASELINE, candidate=b"Modified"
        )

    assert store.get(proposal.correction_id) is None

def test_error_search(correction_env):
    result = save(correction_env)
    store = correction_env[0]
    assert store.list_for_error(result.error_id) == (result,)
    assert store.list_for_error("0" * 32) == ()


@pytest.mark.parametrize("column,value", [
    ("digest", "0" * 64),
    ("payload", "{}"),
    ("error_id", "0" * 32),
])
def test_corrupted_record(correction_env, tmp_path, column, value):
    result = save(correction_env)

    with closing(sqlite3.connect(
        tmp_path / "corrections.sqlite3"
    )) as conn:
        with conn:
            conn.execute(
                f"UPDATE corrections SET {column} = ?",
                (value,),
            )

    with pytest.raises(CorrectionError):
        correction_env[0].get(result.correction_id)


def test_missing_record(correction_env):
    assert correction_env[0].get("0" * 32) is None


def test_capacity(correction_env, monkeypatch):
    monkeypatch.setattr(CorrectionStore, "MAX_RECORDS", 0)

    with pytest.raises(CorrectionError):
        save(correction_env)


def test_overwrite(correction_env, tmp_path):
    with pytest.raises(FileExistsError):
        CorrectionStore(
            tmp_path / "corrections.sqlite3",
            correction_env[2], create=True,
        )


def test_invalid_schema(correction_env, tmp_path):
    path = tmp_path / "corrections.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("PRAGMA user_version = 99")

    with pytest.raises(CorrectionError):
        CorrectionStore(path, correction_env[2])
