import sqlite3
import pytest

from dataclasses import replace
from datetime import timedelta
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

from development_manager.knowledge.error_registry import (
    ErrorRegistry, ErrorRegistryError,
)
from development_manager.tests.test_error_record import record


@pytest.fixture
def store(tmp_path):
    return ErrorRegistry(tmp_path / "errors.sqlite3", create=True)


def test_empty(store):
    assert store.list_recent() == ()
    assert store.get("0" * 32) is None


def test_roundtrip(store):
    item = record()
    assert store.register(item) == item
    assert store.get(item.error_id) == item


def test_restart(store, tmp_path):
    item = store.register(record())
    restored = ErrorRegistry(tmp_path / "errors.sqlite3")
    assert restored.get(item.error_id) == item


def test_duplicate(store):
    item = record()
    assert store.register(item) == store.register(item)
    assert len(store.list_recent()) == 1


def test_conflict(store):
    item = store.register(record())
    changed = replace(item, summary="Different error")
    with pytest.raises(ErrorRegistryError):
        store.register(changed)
    assert store.get(item.error_id) == item


def test_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        ErrorRegistry(path)
    assert not path.exists()


def test_overwrite_blocked(store, tmp_path):
    with pytest.raises(FileExistsError):
        ErrorRegistry(tmp_path / "errors.sqlite3", create=True)


def test_capacity(store, monkeypatch):
    monkeypatch.setattr(ErrorRegistry, "MAX_RECORDS", 1)
    store.register(record())
    with pytest.raises(ErrorRegistryError):
        store.register(record())

def test_recent_order(store):
    first = store.register(record())
    second = store.register(replace(
        record(),
        created_at=first.created_at + timedelta(seconds=1),
    ))
    assert store.list_recent() == (second, first)
    assert store.list_recent(1) == (second,)


@pytest.mark.parametrize("limit", [True, 0, 1001, "1"])
def test_query_limit(store, limit):
    with pytest.raises(ValueError):
        store.list_recent(limit)


def test_concurrent_registration(store):
    item = record()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(store.register, [item] * 8))

    assert all(result == item for result in results)
    assert len(store.list_recent()) == 1


def test_invalid_schema(store, tmp_path):
    path = tmp_path / "errors.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("PRAGMA user_version = 99")

    with pytest.raises(ErrorRegistryError):
        ErrorRegistry(path)


def test_corrupted_record(store, tmp_path):
    item = store.register(record())

    with closing(sqlite3.connect(
        tmp_path / "errors.sqlite3"
    )) as conn:
        with conn:
            conn.execute(
                "UPDATE errors SET domain = '' WHERE error_id = ?",
                (item.error_id,),
            )

    with pytest.raises(ValueError):
        store.get(item.error_id)
