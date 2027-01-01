import sqlite3

from contextlib import closing
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueError,
)


@pytest.fixture
def store(tmp_path):
    return LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )


def job(source=b"value = 42"):
    return LinuxWorkerJob(LinuxWorkerOperation.SYNTAX_CHECK, source)


def complete(store):
    request = job()
    store.enqueue(request)
    record = store.claim_next()

    return store.finish(
        request.job_id,
        record.attempt_id,
        LinuxWorkerResult(
            request.job_id, request.digest, LinuxWorkerJobState.PASSED
        ),
    )


def test_archive_persists(store, tmp_path):
    record = complete(store)

    assert store.archive_finished() == (record.job.job_id,)
    assert store.summary().total == 0
    assert store.archive_summary()["total"] == 1

    reopened = LinuxWorkerQueueStore(tmp_path / "queue.sqlite3")

    assert reopened.get(record.job.job_id) == record
    assert reopened.enqueue(record.job) == record
    assert reopened.claim_next() is None

    with pytest.raises(LinuxWorkerQueueError):
        reopened.enqueue(replace(record.job, payload=b"changed"))


def test_capacity_restored(store, monkeypatch):
    monkeypatch.setattr(LinuxWorkerQueueStore, "MAX_JOBS", 1)

    complete(store)

    with pytest.raises(LinuxWorkerQueueError):
        store.enqueue(job())

    store.archive_finished()
    store.enqueue(job())

    assert store.summary().queued == 1
    assert store.archive_summary()["total"] == 1


def test_active_jobs_preserved(store):
    record = complete(store)

    store.enqueue(job())
    active = store.claim_next()
    pending = job()
    store.enqueue(pending)

    assert store.archive_finished() == (record.job.job_id,)
    assert store.current() == active
    assert store.get(pending.job_id).state.value == "queued"


@pytest.mark.parametrize("attribute, limit", [
    ("MAX_ARCHIVE_JOBS", 1),
    ("MAX_ARCHIVE_BYTES", 1),
])
def test_archive_limit(store, monkeypatch, attribute, limit):
    complete(store)
    complete(store)

    monkeypatch.setattr(LinuxWorkerQueueStore, attribute, limit)

    with pytest.raises(LinuxWorkerQueueError):
        store.archive_finished()

    assert store.summary().finished == 2
    assert store.archive_summary()["total"] == 0


@pytest.mark.parametrize("limit", [0, 129, True])
def test_invalid_limit(store, limit):
    with pytest.raises(ValueError):
        store.archive_finished(limit=limit)


def test_concurrent_archive(store):
    records = [complete(store) for _ in range(4)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda _: store.archive_finished(),
            range(2),
        ))

    ids = [job_id for batch in results for job_id in batch]

    assert len(ids) == 4
    assert len(set(ids)) == 4
    assert set(ids) == {item.job.job_id for item in records}
    assert store.archive_summary()["total"] == 4


def test_legacy_database(store, tmp_path):
    record = complete(store)
    path = tmp_path / "queue.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute(
                "ALTER TABLE linux_worker_jobs DROP COLUMN archived"
            )
            conn.execute(
                "ALTER TABLE linux_worker_jobs DROP COLUMN result_pytest_report"
            )

    reopened = LinuxWorkerQueueStore(path)

    assert reopened.get(record.job.job_id) == record
    assert reopened.archive_finished() == (record.job.job_id,)
    assert reopened.archive_summary()["total"] == 1


def test_admin_commands(store, tmp_path, capsys):
    import json
    from development_manager.execution.linux_worker_admin import main

    record = complete(store)
    path = str(tmp_path / "queue.sqlite3")

    assert main(["status", "--database", path]) == 0
    status = json.loads(capsys.readouterr().out)

    assert status["queue"]["finished"] == 1
    assert status["archive"]["total"] == 0

    assert main(["archive", "--database", path]) == 0
    status = json.loads(capsys.readouterr().out)

    assert status["archived_now"] == 1
    assert status["queue"]["total"] == 0
    assert status["archive"]["total"] == 1
    assert store.get(record.job.job_id) == record


def test_admin_missing_database(tmp_path):
    from development_manager.execution.linux_worker_admin import main

    path = tmp_path / "missing.sqlite3"

    assert main(["status", "--database", str(path)]) == 1
    assert not path.exists()
