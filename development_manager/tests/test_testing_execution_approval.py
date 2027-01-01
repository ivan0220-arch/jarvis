import pytest

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_source_snapshot import (
    schedule, PATH, CONTENT,
)


OWNER = object()


@pytest.fixture
def env(tmp_path):
    plan = schedule()
    source = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 42",
    })

    store = Store(
        tmp_path / "schedule.sqlite3",
        plan,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    return store, plan, source


def approve(env):
    store, plan, source = env

    return store.approve(
        source.bind(plan),
        owner_context=OWNER,
        snapshot=source,
    )


def test_authorized_execution(env):
    store, plan, source = env

    approve(env)

    assert store.execution_approved(source)

    record = store.claim_next(snapshot=source)

    assert record.state == State.RUNNING


def test_unauthorized_execution(env):
    store, plan, source = env

    with pytest.raises(PermissionError):
        store.approve(
            source.bind(plan),
            owner_context=object(),
            snapshot=source,
        )

    assert not store.execution_approved(source)


def test_wrong_digest(env):
    store, plan, source = env

    with pytest.raises(ValueError):
        store.approve(
            "0" * 64,
            owner_context=OWNER,
            snapshot=source,
        )

    assert not store.approved


def test_changed_source_blocked(env):
    store, plan, source = env
    approve(env)

    changed = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 99",
    })

    assert not store.execution_approved(changed)

    with pytest.raises(RuntimeError):
        store.claim_next(snapshot=changed)

    assert store.snapshot()[0].state == State.QUEUED


def test_missing_snapshot_blocked(env):
    store, plan, source = env
    approve(env)

    with pytest.raises(RuntimeError):
        store.claim_next()


def test_legacy_approval_blocks_execution(env):
    store, plan, source = env

    store.approve(plan.digest, owner_context=OWNER)

    with pytest.raises(RuntimeError):
        store.claim_next(snapshot=source)


def test_approval_persists(env, tmp_path):
    store, plan, source = env

    token = approve(env)

    restored = Store(
        tmp_path / "schedule.sqlite3",
        plan,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    assert restored.execution_approved(source)

    assert restored.approve(
        source.bind(plan),
        owner_context=OWNER,
        snapshot=source,
    ) == token

    assert restored.claim_next(snapshot=source) is not None


def test_upgrade_before_execution(env):
    store, plan, source = env

    store.approve(plan.digest, owner_context=OWNER)
    approve(env)

    assert store.execution_approved(source)


def test_upgrade_after_execution_blocked(env):
    store, plan, source = env

    store.approve(plan.digest, owner_context=OWNER)
    store.claim_next()

    with pytest.raises(RuntimeError):
        approve(env)
