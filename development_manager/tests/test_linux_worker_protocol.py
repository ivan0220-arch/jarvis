import base64
import json

from dataclasses import replace

import pytest

from development_manager.execution.linux_worker_protocol import (
    MAX_PAYLOAD,
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerProtocolError,
    parse_worker_reply,
)


def make_job():
    return LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )


def reply(job, **changes):
    data = {
        "version": 1,
        "job_id": job.job_id,
        "job_digest": job.digest,
        "state": "passed",
        "line": None,
        "column": None,
    }

    data.update(changes)

    return json.dumps(data).encode()


def test_serialization():
    job = make_job()
    data = json.loads(job.serialize())

    assert data["job_id"] == job.job_id
    assert data["job_digest"] == job.digest
    assert data["payload_sha256"] == job.payload_sha256
    assert base64.b64decode(data["payload"]) == job.payload
    assert "value = 42" not in repr(job)


def test_digest_binding():
    job = make_job()

    assert replace(job, payload=b"changed").digest != job.digest
    assert replace(job, timeout_seconds=31).digest != job.digest
    assert replace(job, job_id="a" * 32).digest != job.digest


@pytest.mark.parametrize("changes", [
    {"operation": "syntax_check"},
    {"payload": "source"},
    {"payload": b"\xff"},
    pytest.param(
        {"payload": b"x" * (MAX_PAYLOAD + 1)},
        id="oversized-payload",
    ),
    {"timeout_seconds": True},
    {"timeout_seconds": 0},
    {"timeout_seconds": 121},
    {"job_id": "../outside"},
    {"job_id": "g" * 32},
])
def test_invalid_job(changes):
    with pytest.raises(LinuxWorkerProtocolError):
        replace(make_job(), **changes)


def test_passed_reply():
    job = make_job()
    result = parse_worker_reply(job, reply(job))

    assert result.successful
    assert result.job_digest == job.digest


def test_failed_reply():
    job = make_job()

    result = parse_worker_reply(
        job,
        reply(job, state="failed", line=1, column=8),
    )

    assert result.state == LinuxWorkerJobState.FAILED
    assert result.line == 1
    assert result.column == 8


@pytest.mark.parametrize("changes", [
    {"version": 2},
    {"version": True},
    {"job_id": "a" * 32},
    {"job_digest": "0" * 64},
    {"state": "running"},
    {"unexpected": True},
    {"line": 1},
    {"state": "failed", "line": True},
    {"state": "failed", "column": -1},
    {"state": "failed", "line": 1000001},
])
def test_invalid_reply(changes):
    job = make_job()

    with pytest.raises(LinuxWorkerProtocolError):
        parse_worker_reply(job, reply(job, **changes))


@pytest.mark.parametrize("raw", [
    b"invalid",
    b"{}",
    b'{"version":1,"version":1}',
    b"x" * 4097,
])
def test_malformed_reply(raw):
    with pytest.raises(LinuxWorkerProtocolError):
        parse_worker_reply(make_job(), raw)
