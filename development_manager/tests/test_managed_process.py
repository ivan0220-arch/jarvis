import asyncio

import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)


async def start(tmp_path, code):
    return await PythonProcessBackend(
        ("-c", code),
        tmp_path,
    ).start()


async def wait(child):
    try:
        return await asyncio.wait_for(
            child.wait(), timeout=10
        )
    finally:
        if child.running:
            await child.stop(grace_seconds=0.1)


async def test_normal_process_exit(tmp_path):
    child = await start(tmp_path, "raise SystemExit(0)")
    result = await wait(child)

    assert result.exit_code == 0
    assert not result.requested_stop
    assert not child.running


async def test_abnormal_process_exit(tmp_path):
    child = await start(tmp_path, "raise SystemExit(7)")
    result = await wait(child)

    assert result.exit_code == 7


async def test_graceful_stop(tmp_path):
    child = await start(
        tmp_path,
        "import sys; assert sys.stdin.buffer.readline() == b'STOP\\n'",
    )

    result = await child.stop(grace_seconds=5)

    assert result.exit_code == 0
    assert result.requested_stop
    assert not result.forced
    assert not child.running


async def test_forced_stop(tmp_path):
    child = await start(
        tmp_path, "import time; time.sleep(60)"
    )

    result = await child.stop(grace_seconds=0.1)

    assert result.requested_stop
    assert result.forced
    assert not child.running


async def test_environment_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("JARVIS_TEST_SECRET", "test-value")

    child = await start(
        tmp_path,
        "import os; assert os.getenv('JARVIS_TEST_SECRET') is None",
    )

    assert (await wait(child)).exit_code == 0


async def test_process_working_directory(tmp_path):
    (tmp_path / "marker.txt").write_text("OK")

    child = await start(
        tmp_path,
        "from pathlib import Path; assert Path('marker.txt').read_text() == 'OK'",
    )

    assert (await wait(child)).exit_code == 0


async def test_concurrent_stop(tmp_path):
    child = await start(
        tmp_path, "import sys; sys.stdin.buffer.readline()"
    )

    first, second = await asyncio.gather(
        child.stop(),
        child.stop(),
    )

    assert first == second
    assert not child.running


async def test_cancelled_wait_can_be_stopped(tmp_path):
    child = await start(
        tmp_path, "import sys; sys.stdin.buffer.readline()"
    )

    task = asyncio.create_task(child.wait())

    await asyncio.sleep(0)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    result = await child.stop()

    assert result.requested_stop
    assert not child.running


async def test_stop_after_exit(tmp_path):
    child = await start(tmp_path, "raise SystemExit(0)")

    result = await wait(child)

    assert await child.stop() == result


@pytest.mark.parametrize("arguments", [
    (),
    ["-c", "pass"],
    ("-c", None),
    ("-c", "bad\0argument"),
])
def test_invalid_arguments(tmp_path, arguments):
    with pytest.raises(ValueError):
        PythonProcessBackend(arguments, tmp_path)


def test_invalid_working_directory(tmp_path):
    target = tmp_path / "file.txt"
    target.write_text("test")

    with pytest.raises(ValueError):
        PythonProcessBackend(("-c", "pass"), target)


async def test_invalid_stop_timeout(tmp_path):
    child = await start(
        tmp_path, "import sys; sys.stdin.buffer.readline()"
    )

    try:
        with pytest.raises(ValueError):
            await child.stop(grace_seconds=-1)
    finally:
        await child.stop()
