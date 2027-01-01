import sqlite3
import pytest

from contextlib import closing

from development_manager.knowledge.experience_store import ExperienceStore
from development_manager.knowledge.experience_record import ExperienceError
from development_manager.tests.test_experience_admission import (
    env, store_env, admission_env, OWNER,
)


@pytest.fixture
def memory(tmp_path, admission_env):
    admission, proposal, data, _ = admission_env

    store = ExperienceStore(
        tmp_path / "experience.sqlite3",
        admission, create=True,
    )

    return store, admission, proposal, data


def save(memory, owner=OWNER):
    store, admission, proposal, data = memory
    plan = admission.prepare(proposal.correction_id, **data)

    return store.register(
        proposal.correction_id, plan.digest,
        owner_context=owner, **data,
    )


def test_roundtrip(memory):
    item = save(memory)
    assert memory[0].get(item.experience_id) == item
    assert memory[0].count() == 1


def test_restart(memory, tmp_path):
    item = save(memory)

    restored = ExperienceStore(
        tmp_path / "experience.sqlite3", memory[1]
    )

    assert restored.get(item.experience_id) == item
    assert restored.count() == 1


def test_duplicate_experience(memory):
    assert save(memory) == save(memory)
    assert memory[0].count() == 1


def test_unauthorized(memory):
    with pytest.raises(PermissionError):
        save(memory, owner=object())

    assert memory[0].count() == 0


def test_wrong_digest(memory):
    store, admission, proposal, data = memory

    with pytest.raises(ExperienceError):
        store.register(
            proposal.correction_id, "0" * 64,
            owner_context=OWNER, **data,
        )

    assert store.count() == 0

@pytest.mark.parametrize("column,value", [
    ("digest", "0" * 64),
    ("payload", "{}"),
    ("owner_review_digest", "0" * 64),
    ("family_digest", "0" * 64),
    ("outcome", "failed_attempt"),
])
def test_corrupted_experience(memory, tmp_path, column, value):
    item = save(memory)

    with closing(sqlite3.connect(
        tmp_path / "experience.sqlite3"
    )) as conn:
        with conn:
            conn.execute(
                f"UPDATE experiences SET {column} = ?",
                (value,),
            )

    with pytest.raises(ExperienceError):
        memory[0].get(item.experience_id)


def test_missing_experience(memory):
    assert memory[0].get("0" * 32) is None


def test_capacity(memory, monkeypatch):
    monkeypatch.setattr(ExperienceStore, "MAX_RECORDS", 0)

    with pytest.raises(ExperienceError):
        save(memory)


def test_overwrite(memory, tmp_path):
    with pytest.raises(FileExistsError):
        ExperienceStore(
            tmp_path / "experience.sqlite3",
            memory[1], create=True,
        )


def test_invalid_schema(memory, tmp_path):
    path = tmp_path / "experience.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("PRAGMA user_version = 99")

    with pytest.raises(ExperienceError):
        ExperienceStore(path, memory[1])

def test_family_search(memory):
    item = save(memory)

    assert memory[0].find_family(item.family_digest) == (item,)


def test_unknown_family(memory):
    assert memory[0].find_family("0" * 64) == ()


def test_family_after_restart(memory, tmp_path):
    item = save(memory)

    restored = ExperienceStore(
        tmp_path / "experience.sqlite3", memory[1]
    )

    assert restored.find_family(item.family_digest) == (item,)


@pytest.mark.parametrize("digest", [
    "",
    "invalid",
    "g" * 64,
    None,
])
def test_invalid_family_digest(memory, digest):
    with pytest.raises(ValueError):
        memory[0].find_family(digest)


@pytest.mark.parametrize("limit", [0, 1001, True, "100"])
def test_invalid_family_limit(memory, limit):
    with pytest.raises(ValueError):
        memory[0].find_family("0" * 64, limit=limit)
