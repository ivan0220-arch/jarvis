import asyncio
import os

import psutil
import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution import managed_process


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Job Objects required",
)


async def launch(tmp_path, program):
    return await PythonProcessBackend(
        ("-c", program),
        tmp_path,
        windows_job=True,
    ).start()


async def test_job_normal_exit(tmp_path):
    program = """
import os
from pathlib import Path

Path("identity.txt").write_text(
    os.environ["JARVIS_RUNTIME_INSTANCE_ID"]
)
"""

    child = await launch(tmp_path, program)

    result = await asyncio.wait_for(child.wait(), 10)

    assert result.exit_code == 0
    assert (tmp_path / "identity.txt").read_text() == child.instance_id


async def test_job_graceful_stop(tmp_path):
    child = await launch(
        tmp_path,
        "import sys; sys.stdin.buffer.readline()",
    )

    result = await child.stop(grace_seconds=3)

    assert result.requested_stop
    assert not result.forced
    assert result.exit_code == 0
    assert not child.running


@pytest.mark.parametrize("forced", [False, True])
async def test_job_removes_descendants(tmp_path, forced):
    program = """
import subprocess
import sys
import time

from pathlib import Path

child = subprocess.Popen([
    sys.executable, "-c",
    "import time; time.sleep(60)"
])

temp = Path("ready.tmp")
temp.write_text(str(child.pid))
temp.replace(Path("ready.txt"))

"""

    program += (
        "time.sleep(60)"
        if forced
        else "sys.stdin.buffer.readline()"
    )

    child = await launch(tmp_path, program)
    ready = tmp_path / "ready.txt"

    try:
        async with asyncio.timeout(10):
            while not ready.exists():
                assert child.running
                await asyncio.sleep(0.02)

        descendant = psutil.Process(int(ready.read_text()))

        result = await child.stop(
            grace_seconds=0.1 if forced else 3
        )

        assert result.forced is forced
        assert not child.running

        await asyncio.to_thread(descendant.wait, timeout=10)

    finally:
        if child.running:
            await child.stop()


async def test_job_setup_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(
        managed_process,
        "WINDOWS_JOB_BOOTSTRAP",
        "raise SystemExit(4)",
    )

    with pytest.raises(RuntimeError, match="job setup failed"):
        await launch(tmp_path, "pass")
