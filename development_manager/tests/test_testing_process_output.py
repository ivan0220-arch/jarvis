import asyncio
import sys

import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows Job Object required",
)
async def test_large_process_output(tmp_path):
    backend = PythonProcessBackend(
        (
            "-c",
            "import sys; sys.stdout.buffer.write(b'x' * 1048576)",
        ),
        tmp_path,
        windows_job=True,
    )

    child = await backend.start()
    reader = asyncio.create_task(child.discard_output())

    try:
        result = await asyncio.wait_for(child.wait(), 20)

        assert result.exit_code == 0
        assert not child.running
        assert not child.cleanup_pending

        await asyncio.wait_for(reader, 5)

    finally:
        if child.running or child.cleanup_pending:
            await asyncio.wait_for(
                child.stop(grace_seconds=0.1), 25
            )

        if not reader.done():
            reader.cancel()

        await asyncio.gather(reader, return_exceptions=True)
