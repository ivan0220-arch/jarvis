import base64
import hashlib
import json
import re

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import uuid4


PROTOCOL_VERSION = 1
MAX_PAYLOAD = 512 * 1024
MAX_PYTEST_PAYLOAD = 8 * 1024 * 1024
MAX_REPLY = 4096


class LinuxWorkerProtocolError(ValueError):
    pass


class LinuxWorkerOperation(StrEnum):
    SYNTAX_CHECK = "syntax_check"
    PYTEST = "pytest"


class LinuxWorkerJobState(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    ERROR = "error"


def canonical(data):
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


@dataclass(frozen=True, slots=True)
class LinuxWorkerJob:
    operation: LinuxWorkerOperation
    payload: bytes = field(repr=False)
    timeout_seconds: int = 30
    job_id: str = field(default_factory=lambda: uuid4().hex)

    def __post_init__(self):
        if type(self.operation) is not LinuxWorkerOperation:
            raise LinuxWorkerProtocolError("Invalid operation")

        if type(self.payload) is not bytes:
            raise LinuxWorkerProtocolError("Invalid payload")

        limit = (
            MAX_PYTEST_PAYLOAD
            if self.operation == LinuxWorkerOperation.PYTEST
            else MAX_PAYLOAD
        )

        if len(self.payload) > limit:
            raise LinuxWorkerProtocolError("Payload limit exceeded")

        try:
            self.payload.decode("utf-8")
        except UnicodeError:
            raise LinuxWorkerProtocolError("Invalid source encoding") from None

        if (
            type(self.timeout_seconds) is not int
            or not 1 <= self.timeout_seconds <= (
                600
                if self.operation == LinuxWorkerOperation.PYTEST
                else 120
            )
        ):
            raise LinuxWorkerProtocolError("Invalid job timeout")

        if type(self.job_id) is not str or not re.fullmatch(
            r"[a-f0-9]{32}", self.job_id
        ):
            raise LinuxWorkerProtocolError("Invalid job identity")

    @property
    def payload_sha256(self):
        return hashlib.sha256(self.payload).hexdigest()

    def header(self):
        return {
            "version": PROTOCOL_VERSION,
            "job_id": self.job_id,
            "operation": self.operation.value,
            "timeout_seconds": self.timeout_seconds,
            "payload_sha256": self.payload_sha256,
        }

    @property
    def digest(self):
        return hashlib.sha256(canonical(self.header())).hexdigest()

    def serialize(self):
        data = self.header()

        data["job_digest"] = self.digest
        data["payload"] = base64.b64encode(
            self.payload
        ).decode("ascii")

        return canonical(data)


@dataclass(frozen=True, slots=True)
class LinuxWorkerResult:
    job_id: str
    job_digest: str
    state: LinuxWorkerJobState
    line: int | None = None
    column: int | None = None
    pytest_report: bytes | None = field(
        default=None, repr=False
    )

    @property
    def successful(self):
        return self.state == LinuxWorkerJobState.PASSED


def unique_pairs(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise LinuxWorkerProtocolError("Duplicate response key")

        result[key] = value

    return result


def parse_worker_reply(job, raw):
    if (
        type(job) is not LinuxWorkerJob
        or type(raw) is not bytes
        or len(raw) > MAX_REPLY
    ):
        raise LinuxWorkerProtocolError("Invalid response")

    try:
        data = json.loads(raw, object_pairs_hook=unique_pairs)
    except (ValueError, UnicodeError, RecursionError):
        raise LinuxWorkerProtocolError("Invalid response JSON") from None

    if (
        type(data) is not dict
        or set(data) != {
            "version", "job_id", "job_digest",
            "state", "line", "column",
        }
        or type(data["version"]) is not int
        or data["version"] != PROTOCOL_VERSION
        or data["job_id"] != job.job_id
        or data["job_digest"] != job.digest
        or data["state"] not in ("passed", "failed")
    ):
        raise LinuxWorkerProtocolError("Response identity mismatch")

    for key in ("line", "column"):
        value = data[key]

        if value is not None and (
            type(value) is not int
            or not 0 <= value <= 1000000
        ):
            raise LinuxWorkerProtocolError("Invalid diagnostic")

    if data["state"] == "passed" and (
        data["line"] is not None
        or data["column"] is not None
    ):
        raise LinuxWorkerProtocolError("Unexpected diagnostic")

    return LinuxWorkerResult(
        job_id=job.job_id,
        job_digest=job.digest,
        state=LinuxWorkerJobState(data["state"]),
        line=data["line"],
        column=data["column"],
    )
