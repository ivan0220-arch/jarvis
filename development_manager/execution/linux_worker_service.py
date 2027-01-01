import asyncio
import json

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
)
from development_manager.execution.linux_pytest_suite import (
    LinuxPytestSuiteError,
)

from development_manager.execution.linux_pytest_suite import (
    LinuxPytestSuite,
)
from development_manager.execution.sandbox_pytest_program import (
    PYTEST_IMAGE,
)

from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)
from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner, SandboxProcessResult,
)
from development_manager.execution.linux_worker_probe import (
    LinuxWorkerProbe, LinuxWorkerState,
)
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
    parse_worker_reply,
)


SYNTAX_PROGRAM = r"""
import base64
import hashlib
import json
import re
import sys
import warnings

warnings.simplefilter("ignore")

def canonical(data):
    return json.dumps(
        data, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")

def unique_pairs(pairs):
    result = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate key")
        result[key] = value

    return result

try:
    raw = sys.stdin.buffer.read(1052673)

    if len(raw) > 1052672:
        raise ValueError("Envelope too large")

    job = json.loads(raw, object_pairs_hook=unique_pairs)

    fields = {
        "version", "job_id", "operation",
        "timeout_seconds", "payload_sha256",
        "job_digest", "payload",
    }

    if (
        type(job) is not dict
        or set(job) != fields
        or type(job["version"]) is not int
        or job["version"] != 1
        or job["operation"] != "syntax_check"
        or type(job["job_id"]) is not str
        or not re.fullmatch(r"[a-f0-9]{32}", job["job_id"])
        or type(job["timeout_seconds"]) is not int
        or not 1 <= job["timeout_seconds"] <= 120
        or type(job["payload"]) is not str
    ):
        raise ValueError("Invalid job")

    payload = base64.b64decode(
        job["payload"], validate=True
    )

    if len(payload) > 512 * 1024:
        raise ValueError("Payload too large")

    if hashlib.sha256(payload).hexdigest() != job["payload_sha256"]:
        raise ValueError("Payload mismatch")

    header = {
        key: job[key]
        for key in fields - {"job_digest", "payload"}
    }

    digest = hashlib.sha256(
        canonical(header)
    ).hexdigest()

    if digest != job["job_digest"]:
        raise ValueError("Job digest mismatch")

    source = payload.decode("utf-8")

except (ValueError, TypeError, KeyError, RecursionError):
    raise SystemExit(2)

state = "passed"
line = None
column = None

try:
    compile(
        source,
        "<worker-source>",
        "exec",
        dont_inherit=True,
    )

except SyntaxError as exc:
    state = "failed"
    line = exc.lineno
    column = exc.offset

print(json.dumps({
    "version": 1,
    "job_id": job["job_id"],
    "job_digest": digest,
    "state": state,
    "line": line,
    "column": column,
}))
"""


from development_manager.execution.linux_worker_health_monitor import (
    LinuxWorkerHealthMonitor,
)


class LinuxWorkerService:
    def __init__(
        self, policy=None, *,
        on_reserve=None, on_cleanup=None,
        health_monitor=None,
        pytest_suite=None,
    ):
        self._runner = SandboxProcessRunner(
            PodmanSandboxCommand(policy=policy),
            on_reserve=on_reserve,
            on_cleanup=on_cleanup,
        )

        self._probe = LinuxWorkerProbe(
            runner=self._runner
        )

        if (
            pytest_suite is not None
            and type(pytest_suite) is not LinuxPytestSuite
        ):
            raise TypeError("Invalid trusted pytest suite")

        self._pytest_suite = pytest_suite
        self._pytest_runner = None
        self._pytest_probe = None

        if pytest_suite is not None:
            self._pytest_runner = SandboxProcessRunner(
                PodmanSandboxCommand(
                    policy=policy,
                    image=PYTEST_IMAGE,
                ),
                on_reserve=on_reserve,
                on_cleanup=on_cleanup,
            )

            self._pytest_probe = LinuxWorkerProbe(
                runner=self._pytest_runner
            )

        self._lock = asyncio.Lock()

        self._health_monitor = (
            LinuxWorkerHealthMonitor()
            if health_monitor is None
            else health_monitor
        )

        if type(self._health_monitor) is not LinuxWorkerHealthMonitor:
            raise TypeError("Invalid health monitor")

    def health_snapshot(self):
        return self._health_monitor.snapshot()

    async def _check_health(self):
        self._health_monitor.invalidate()
        report = await self._probe.check()
        self._health_monitor.record(report)
        return report

    async def health(self):
        async with self._lock:
            return await self._check_health()

    async def _execute_pytest(self, job):
        def report(state, raw=None):
            return LinuxWorkerResult(
                job_id=job.job_id,
                job_digest=job.digest,
                state=state,
                pytest_report=raw,
            )

        if self._pytest_suite is None:
            return report(LinuxWorkerJobState.BLOCKED)

        baseline = None

        try:
            request = self._pytest_suite.decode(job.payload)
        except LinuxPytestSuiteError:
            try:
                baseline = self._pytest_suite.decode_baseline(job.payload)
            except LinuxPytestSuiteError:
                return report(LinuxWorkerJobState.BLOCKED)

        async with self._lock:
            self._health_monitor.invalidate()

            try:
                health = await self._pytest_probe.check()

                if not health.ready:
                    states = {
                        LinuxWorkerState.UNSAFE: LinuxWorkerJobState.BLOCKED,
                        LinuxWorkerState.TIMEOUT: LinuxWorkerJobState.TIMEOUT,
                        LinuxWorkerState.UNAVAILABLE: LinuxWorkerJobState.UNAVAILABLE,
                    }
                    return report(
                        states.get(
                            health.state,
                            LinuxWorkerJobState.ERROR,
                        )
                    )

                backend = self._pytest_suite.backend(
                    self._pytest_runner
                )

                if baseline is None:
                    outcome = await backend.run_tests(
                        request,
                        timeout_seconds=job.timeout_seconds,
                    )
                else:
                    path, nodes = baseline

                    outcome = await self._pytest_suite.run_baseline(
                        self._pytest_runner,
                        path,
                        nodes,
                        timeout_seconds=job.timeout_seconds,
                    )

                    if (
                        outcome.errors
                        or outcome.exit_code not in (0, 1)
                        or outcome.passed + outcome.failed
                        + outcome.skipped != len(nodes)
                    ):
                        return report(LinuxWorkerJobState.ERROR)

                classified = AutomaticTestingService._classify(
                    outcome
                )

                if classified.value not in ("passed", "failed"):
                    return report(LinuxWorkerJobState.ERROR)

                raw = json.dumps({
                    "status": "tested",
                    "exit_code": outcome.exit_code,
                    "passed": outcome.passed,
                    "failed": outcome.failed,
                    "errors": outcome.errors,
                    "skipped": outcome.skipped,
                    **({"diagnostics": [
                        {"kind": item.kind, "test_id": item.test_id}
                        for item in outcome.diagnostics
                    ]} if outcome.diagnostics else {}),
                }, sort_keys=True, separators=(",", ":")).encode()

                return report(
                    LinuxWorkerJobState(classified.value),
                    raw,
                )

            except asyncio.CancelledError:
                raise
            except TimeoutError:
                return report(LinuxWorkerJobState.TIMEOUT)
            except OSError:
                return report(LinuxWorkerJobState.UNAVAILABLE)
            except Exception:
                return report(LinuxWorkerJobState.ERROR)
            finally:
                self._health_monitor.invalidate()

    async def execute(self, job):
        if type(job) is not LinuxWorkerJob:
            raise TypeError("Invalid worker job")

        def report(state):
            return LinuxWorkerResult(
                job_id=job.job_id,
                job_digest=job.digest,
                state=state,
            )

        if job.operation == LinuxWorkerOperation.PYTEST:
            return await self._execute_pytest(job)

        if job.operation != LinuxWorkerOperation.SYNTAX_CHECK:
            return report(LinuxWorkerJobState.BLOCKED)

        async with self._lock:
            health = await self._check_health()

            if not health.ready:
                states = {
                    LinuxWorkerState.UNSAFE: LinuxWorkerJobState.BLOCKED,
                    LinuxWorkerState.TIMEOUT: LinuxWorkerJobState.TIMEOUT,
                    LinuxWorkerState.UNAVAILABLE: LinuxWorkerJobState.UNAVAILABLE,
                }

                return report(
                    states.get(
                        health.state,
                        LinuxWorkerJobState.ERROR,
                    )
                )

            try:
                result = await self._runner.run(
                    SYNTAX_PROGRAM,
                    job.serialize(),
                    timeout_seconds=job.timeout_seconds,
                )

                if (
                    type(result) is not SandboxProcessResult
                    or type(result.exit_code) is not int
                    or result.exit_code != 0
                ):
                    self._health_monitor.invalidate()
                    return report(LinuxWorkerJobState.ERROR)

                return parse_worker_reply(job, result.output)

            except asyncio.CancelledError:
                self._health_monitor.invalidate()
                raise

            except TimeoutError:
                self._health_monitor.invalidate()
                return report(LinuxWorkerJobState.TIMEOUT)

            except OSError:
                self._health_monitor.invalidate()
                return report(LinuxWorkerJobState.UNAVAILABLE)

            except Exception:
                self._health_monitor.invalidate()
                return report(LinuxWorkerJobState.ERROR)
