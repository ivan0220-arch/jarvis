from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.execution.runtime_journal import (
    RuntimeJournal,
    RuntimeEventKind as Kind,
)

from development_manager.execution.runtime_health_monitor import (
    HealthFailure,
)


RUN = "a" * 32
INSTANCE = "b" * 32


@pytest.fixture
def journal(tmp_path):
    return RuntimeJournal(tmp_path / "runtime.sqlite3")


def test_empty_journal(journal):
    assert journal.list_recent() == ()


def test_started_event(journal):
    event = journal.record(
        Kind.STARTED,
        run_id=RUN,
        instance_id=INSTANCE,
        pid=123,
    )

    assert event.sequence == 1
    assert event.kind == Kind.STARTED
    assert journal.list_recent() == (event,)


def test_persistence(tmp_path):
    path = tmp_path / "runtime.sqlite3"

    first = RuntimeJournal(path)
    event = first.record(Kind.STOPPED, run_id=RUN)

    second = RuntimeJournal(path)

    assert second.list_recent() == (event,)


def test_health_failure(journal):
    event = journal.record(
        Kind.EXITED,
        run_id=RUN,
        instance_id=INSTANCE,
        pid=123,
        exit_code=0,
        health_failure=HealthFailure.READINESS_LOST,
    )

    assert event.health_failure == HealthFailure.READINESS_LOST
    assert journal.list_recent()[0] == event


def test_retention(tmp_path):
    journal = RuntimeJournal(
        tmp_path / "runtime.sqlite3",
        max_events=3,
    )

    for _ in range(5):
        journal.record(Kind.STOPPED, run_id=RUN)

    assert [
        event.sequence for event in journal.list_recent()
    ] == [5, 4, 3]


def test_filter_by_run(journal):
    journal.record(Kind.STOPPED, run_id=RUN)
    journal.record(Kind.ERROR, run_id="c" * 32)

    events = journal.list_recent(run_id=RUN)

    assert len(events) == 1
    assert events[0].kind == Kind.STOPPED
    assert len(journal.list_recent(limit=1)) == 1


def test_concurrent_writes(journal):
    def write(_):
        return journal.record(
            Kind.STOPPED, run_id=RUN
        )

    with ThreadPoolExecutor(max_workers=4) as pool:
        events = list(pool.map(write, range(16)))

    assert len({event.sequence for event in events}) == 16
    assert len(journal.list_recent()) == 16


@pytest.mark.parametrize("kind,kwargs", [
    ("started", {}),
    (Kind.STOPPED, {"run_id": "invalid"}),
    (Kind.STARTED, {"instance_id": INSTANCE, "pid": True}),
    (Kind.STARTED, {"instance_id": INSTANCE}),
    (Kind.EXITED, {"instance_id": INSTANCE, "pid": 123}),
    (Kind.EXITED, {
        "instance_id": INSTANCE,
        "pid": 123,
        "exit_code": 1,
        "health_failure": "invalid",
    }),
    (Kind.STOPPED, {"exit_code": 0}),
    (Kind.STARTED, {"instance_id": "bad", "pid": 123}),
])
def test_invalid_event(journal, kind, kwargs):
    arguments = {"run_id": RUN, **kwargs}

    with pytest.raises(ValueError):
        journal.record(kind, **arguments)

    assert journal.list_recent() == ()
