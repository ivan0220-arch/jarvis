import asyncio
import json
import shutil
import sys
import tempfile

from pathlib import Path

from development_manager.execution.managed_process import (
    PythonProcessBackend,
    ProcessCleanupUncertain,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore,
    ScheduleState,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_execution_workspace import (
    TestExecutionWorkspace,
)
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.testing_windows_program import (
    WINDOWS_PYTEST_PROGRAM,
)
from development_manager.execution.testing_windows_result import (
    classify_windows_result,
    extract_windows_diagnostics,
)


class WindowsTestExecutor:

    def __init__(self, store, snapshot):
        if sys.platform != "win32":
            raise RuntimeError("Windows required")

        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        self._store = store
        self._snapshot = snapshot
        self._workspace = TestExecutionWorkspace()
        self._lock = asyncio.Lock()

    async def run_next(self):
        async with self._lock:
            task = asyncio.create_task(self._run_next())

            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                await asyncio.shield(task)
                raise

    async def _run_next(self):
        record = self._store.claim_next(
            snapshot=self._snapshot,
            platform=TestPlatform.WINDOWS,
        )

        if record is None:
            return None

        directory = None
        diagnostics = ()

        try:
            directory = Path(tempfile.mkdtemp(
                prefix="jarvis-test-"
            )).resolve(strict=True)

            root = self._workspace.materialize(
                self._snapshot,
                self._snapshot.digest,
                directory / "source",
            )

            request = directory / "request.json"

            request.write_text(json.dumps({
                "path": record.task.path,
                "node_ids": record.task.node_ids,
            }), encoding="utf-8")

            (directory / "pytest.ini").write_text(
                "[pytest]\nasyncio_mode = auto\n",
                encoding="utf-8",
            )

            self._workspace.verify(self._snapshot, root)

            state, diagnostics = await self._execute(
                record, root, request
            )

        except (ProcessCleanupUncertain, asyncio.CancelledError):
            raise

        except Exception:
            state = ScheduleState.ERROR

        if directory is not None:
            try:
                shutil.rmtree(directory)
            except OSError:
                state = ScheduleState.ERROR

        return self._store.finish(
            record.position,
            record.attempt_id,
            state,
            diagnostics=diagnostics,
        )

    @staticmethod
    async def _stop_verified(child):
        try:
            await asyncio.wait_for(
                child.stop(grace_seconds=0.1),
                timeout=25,
            )

            if child.running or child.cleanup_pending:
                raise RuntimeError("Cleanup incomplete")

        except BaseException as exc:
            raise ProcessCleanupUncertain(
                "Test process cleanup not verified"
            ) from exc

    async def _execute(self, record, root, request):
        backend = PythonProcessBackend(
            ("-c", WINDOWS_PYTEST_PROGRAM, str(request)),
            root,
            windows_job=True,
        )

        child = await backend.start()
        reader = asyncio.create_task(child.discard_output())

        try:
            try:
                result = await asyncio.wait_for(
                    child.wait(),
                    timeout=record.task.timeout_seconds,
                )

            except TimeoutError:
                await self._stop_verified(child)
                return ScheduleState.TIMEOUT, ()

            except BaseException:
                await self._stop_verified(child)
                raise

            if child.running or child.cleanup_pending:
                await self._stop_verified(child)
                return ScheduleState.ERROR, ()

            await asyncio.wait_for(reader, timeout=5)

            if result.forced or result.requested_stop:
                return ScheduleState.ERROR, ()

            report = request.parent / "report.json"

            if (
                report.is_symlink()
                or report.is_junction()
                or not report.is_file()
            ):
                return ScheduleState.ERROR, ()

            with report.open("rb") as file:
                raw = file.read(32769)

            state = classify_windows_result(
                raw,
                result.exit_code,
                len(record.task.node_ids),
            )

            diagnostics = extract_windows_diagnostics(
                raw, record.task, self._snapshot
            )

            if state is ScheduleState.PASSED and diagnostics:
                return ScheduleState.ERROR, ()

            return state, diagnostics

        finally:
            if not reader.done():
                reader.cancel()

            await asyncio.gather(reader, return_exceptions=True)
