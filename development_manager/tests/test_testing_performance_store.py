import sqlite3

from contextlib import closing

import pytest

from development_manager.execution.testing_performance_store import (
    PerformanceBaseline as Baseline,
    PerformanceBaselineStore as Store,
)
from development_manager.execution.testing_performance_budget import (
    PerformanceBudget as Budget,
    PerformanceState as State,
)
from development_manager.tests.test_testing_performance_budget import sample


OWNER = object()


@pytest.fixture
def env(tmp_path):
    path = tmp_path / "performance.sqlite3"

    store = Store(
        path, create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    baseline = Baseline(
        sample((1, 1, 1)), Budget(2, 5)
    )

    return store, baseline, path


def register(env):
    store, baseline, _ = env

    return store.register(
        baseline, baseline.digest, owner_context=OWNER
    )


def test_unauthorized(env):
    store, baseline, _ = env

    with pytest.raises(PermissionError):
        store.register(
            baseline, baseline.digest, owner_context=object()
        )


def test_wrong_digest(env):
    store, baseline, _ = env

    with pytest.raises(ValueError):
        store.register(
            baseline, "0" * 64, owner_context=OWNER
        )


def test_persistent_baseline(env):
    _, baseline, path = env
    digest = register(env)

    restored = Store(path)

    assert restored.get(digest) == baseline
    assert register(env) == digest


def test_previous_baseline_preserved(env):
    store, baseline, _ = env

    previous = register(env)

    changed = Baseline(sample((1.1, 1.1, 1.1)), Budget(2, 5))

    current = store.register(
        changed, changed.digest, owner_context=OWNER
    )

    assert current != previous
    assert store.get(previous) == baseline
    assert store.get(current) == changed


def test_detect_regression(env):
    store, _, _ = env
    digest = register(env)

    result = store.evaluate(
        digest, sample((1.5, 1.5, 1.5))
    )

    assert result.state == State.REGRESSION


def test_corrupt_baseline(env):
    store, _, path = env
    digest = register(env)

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute(
                "UPDATE performance_baselines SET payload = ? "
                "WHERE digest = ?",
                (b"tampered", digest),
            )

    with pytest.raises(RuntimeError):
        store.get(digest)


def test_missing_baseline(env):
    store, _, _ = env

    with pytest.raises(RuntimeError):
        store.evaluate("0" * 64, sample((1, 1, 1)))


def test_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        Store(path)

    assert not path.exists()


def test_storage_limit(env, monkeypatch):
    store, _, _ = env

    register(env)
    monkeypatch.setattr(Store, "MAX_BASELINES", 1)

    changed = Baseline(sample((1.1, 1.1, 1.1)), Budget(2, 5))

    with pytest.raises(RuntimeError):
        store.register(
            changed, changed.digest, owner_context=OWNER
        )
