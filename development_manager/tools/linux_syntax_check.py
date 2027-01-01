import asyncio

from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
)
from development_manager.execution.linux_worker_component import (
    LinuxWorkerComponent,
)
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    MAX_PAYLOAD,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueState,
)


class LinuxSyntaxCheckTool(Tool):
    name = "linux_syntax_check"

    def __init__(
        self, component, *,
        wait_seconds=150,
        poll_interval=0.1,
    ):
        if type(component) is not LinuxWorkerComponent:
            raise TypeError("Invalid Linux Worker component")

        if (
            type(wait_seconds) not in (int, float)
            or not 0.05 <= wait_seconds <= 180
        ):
            raise ValueError("Invalid result timeout")

        if (
            type(poll_interval) not in (int, float)
            or not 0.02 <= poll_interval <= 2
        ):
            raise ValueError("Invalid poll interval")

        self._component = component
        self._wait = wait_seconds
        self._interval = poll_interval

    def _failure(self, error, output=None):
        return ToolResult(
            tool=self.name,
            success=False,
            output=output,
            error=error,
        )

    def _result(self, record):
        result = record.result

        return ToolResult(
            tool=self.name,
            success=result.successful,
            output={
                "job_id": record.job.job_id,
                "state": result.state.value,
                "attempts": record.attempts,
                "valid": (
                    True if result.state == LinuxWorkerJobState.PASSED
                    else False if result.state == LinuxWorkerJobState.FAILED
                    else None
                ),
                "line": result.line,
                "column": result.column,
            },
            error=(
                None if result.successful
                else "Linux syntax check unsuccessful"
            ),
        )

    def _pending(self, record):
        return self._failure(
            "Worker result pending",
            {
                "job_id": record.job.job_id,
                "state": "pending",
                "queue_state": record.state.value,
                "attempts": record.attempts,
            },
        )

    async def run(self, request: ToolRequest) -> ToolResult:
        if (
            not isinstance(request, ToolRequest)
            or request.name != self.name
            or type(request.arguments) is not dict
        ):
            return self._failure("Invalid request")

        args = request.arguments

        if set(args) - {"source", "timeout_seconds", "job_id"}:
            return self._failure("Unsupported arguments")

        source = args.get("source")

        if type(source) is not str or len(source) > MAX_PAYLOAD:
            return self._failure("Invalid source")

        try:
            options = {}

            if "job_id" in args:
                options["job_id"] = args["job_id"]

            job = LinuxWorkerJob(
                LinuxWorkerOperation.SYNTAX_CHECK,
                source.encode("utf-8"),
                timeout_seconds=args.get("timeout_seconds", 30),
                **options,
            )

        except (ValueError, TypeError):
            return self._failure("Invalid worker job")

        try:
            record = self._component.get_job(job.job_id)

            if record is None:
                record = self._component.submit(job)

            if record.job != job:
                return self._failure("Job identity conflict")

            try:
                async with asyncio.timeout(self._wait):
                    while True:
                        if record.state == LinuxWorkerQueueState.FINISHED:
                            return self._result(record)

                        if not self._component.snapshot().active:
                            return self._pending(record)

                        await asyncio.sleep(self._interval)

                        record = self._component.get_job(job.job_id)

                        if record is None or record.job != job:
                            return self._failure("Worker job unavailable")

            except TimeoutError:
                return self._pending(record)

        except Exception:
            return self._failure("Linux Worker unavailable")
