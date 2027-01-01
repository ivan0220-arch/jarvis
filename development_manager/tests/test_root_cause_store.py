import sqlite3
import pytest

from contextlib import closing

from development_manager.knowledge.root_cause_store import RootCauseStore
from development_manager.knowledge.root_cause import RootCauseError
from development_manager.knowledge.root_cause_review import RootCauseDecision
from development_manager.tests.test_root_cause_review import env, OWNER


@pytest.fixture
def store_env(tmp_path, env):
    reviewer, item, materials = env

    store = RootCauseStore(
        tmp_path / "causes.sqlite3",
        reviewer._registry,
        owner_authorizer=lambda owner: owner is OWNER,
        create=True,
    )

    return store, item, materials, reviewer._registry


def register(env, accept=True, owner=OWNER):
    store, item, materials, _ = env
    return store.register(
        item, materials, store.prepare(item, materials),
        owner_context=owner, accept=accept,
    )


@pytest.mark.parametrize("accept,expected", [
    (True, RootCauseDecision.ACCEPTED),
    (False, RootCauseDecision.REJECTED),
])
def test_registration(store_env, accept, expected):
    result = register(store_env, accept)
    assert result.review.decision is expected


def test_restart(store_env, tmp_path):
    result = register(store_env)
    restored = RootCauseStore(
        tmp_path / "causes.sqlite3", store_env[3],
        owner_authorizer=lambda owner: owner is OWNER,
    )
    assert restored.get(result.hypothesis.hypothesis_id) == result


def test_duplicate(store_env):
    assert register(store_env) == register(store_env)


def test_conflicting_decision(store_env):
    register(store_env)
    with pytest.raises(RootCauseError):
        register(store_env, accept=False)


def test_unauthorized(store_env):
    with pytest.raises(PermissionError):
        register(store_env, owner=object())

    assert store_env[0].get(store_env[1].hypothesis_id) is None

@pytest.mark.parametrize("column,value", [
    ("explanation", "Changed cause"),
    ("review_digest", "0" * 64),
    ("decision", "rejected"),
    ("decision_digest", "0" * 64),
])
def test_corrupted_record(store_env, tmp_path, column, value):
    result = register(store_env)

    with closing(sqlite3.connect(
        tmp_path / "causes.sqlite3"
    )) as conn:
        with conn:
            conn.execute(
                f"UPDATE root_causes SET {column} = ?",
                (value,),
            )

    with pytest.raises(RootCauseError):
        store_env[0].get(result.hypothesis.hypothesis_id)


def test_missing_record(store_env):
    store, item, _, _ = store_env
    assert store.get(item.hypothesis_id) is None


def test_capacity(store_env, monkeypatch):
    monkeypatch.setattr(RootCauseStore, "MAX_RECORDS", 0)

    with pytest.raises(RootCauseError):
        register(store_env)
