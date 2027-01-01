import pytest

from dataclasses import replace

from development_manager.knowledge.error_registry import ErrorRegistry
from development_manager.tests.test_error_record import record


@pytest.fixture
def store(tmp_path):
    return ErrorRegistry(tmp_path / "errors.sqlite3", create=True)


def test_matching_error(store):
    previous = store.register(record())
    assert store.find_related(record(), exact=True) == (previous,)


def test_exclude_self(store):
    previous = store.register(record())
    assert store.find_related(previous) == ()


def test_family_match(store):
    previous = store.register(record())
    current = replace(record(), observed="Timeout")

    assert store.find_related(current) == (previous,)
    assert store.find_related(current, exact=True) == ()


@pytest.mark.parametrize("name,value", [
    ("domain", "cad"),
    ("component", "another_component"),
    ("error_code", "OTHER_ERROR"),
])
def test_unrelated_error(store, name, value):
    store.register(record())
    current = replace(record(), **{name: value})
    assert store.find_related(current) == ()


def test_normalized_search(store):
    previous = store.register(record())
    current = replace(
        record(), domain="SOFTWARE", error_code="startup_failed"
    )
    assert store.find_related(current, exact=True) == (previous,)


def test_search_after_restart(store, tmp_path):
    previous = store.register(record())
    restored = ErrorRegistry(tmp_path / "errors.sqlite3")
    assert restored.find_related(record()) == (previous,)


def test_search_limit(store):
    store.register(record())
    store.register(record())
    assert len(store.find_related(record(), limit=1)) == 1


def test_invalid_mode(store):
    with pytest.raises(TypeError):
        store.find_related(record(), exact="true")
