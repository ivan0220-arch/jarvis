import subprocess
import sys

from pathlib import Path

import pytest

from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
    RuntimeLockBusy,
)


ROOT = Path(__file__).resolve().parents[2]

PROGRAM = """
import os
import sys

from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
    RuntimeLockBusy,
)

try:
    lock = RuntimeInstanceLock(sys.argv[1])
    lock.acquire()
except RuntimeLockBusy:
    raise SystemExit(23)

if sys.argv[2] == "crash":
    os._exit(17)

lock.release()
"""


def child(path, mode="normal"):
    return subprocess.run(
        [sys.executable, "-B", "-c", PROGRAM, str(path), mode],
        cwd=ROOT,
        capture_output=True,
        timeout=15,
    )


def test_acquire_release(tmp_path):
    lock = RuntimeInstanceLock(tmp_path / "runtime.lock")

    assert not lock.acquired

    lock.acquire()
    assert lock.acquired

    lock.release()
    assert not lock.acquired


def test_duplicate_acquisition(tmp_path):
    lock = RuntimeInstanceLock(tmp_path / "runtime.lock")

    with lock:
        with pytest.raises(RuntimeError):
            lock.acquire()


def test_independent_locks(tmp_path):
    first = RuntimeInstanceLock(tmp_path / "first.lock")
    second = RuntimeInstanceLock(tmp_path / "second.lock")

    with first, second:
        assert first.acquired
        assert second.acquired


def test_context_exception(tmp_path):
    lock = RuntimeInstanceLock(tmp_path / "runtime.lock")

    with pytest.raises(ValueError):
        with lock:
            raise ValueError("Simulated failure")

    assert not lock.acquired

    with lock:
        assert lock.acquired


def test_cross_process_exclusion(tmp_path):
    path = tmp_path / "runtime.lock"

    with RuntimeInstanceLock(path):
        result = child(path)
        assert result.returncode == 23, result.stderr

    result = child(path)
    assert result.returncode == 0, result.stderr


def test_recovery_after_crash(tmp_path):
    path = tmp_path / "runtime.lock"

    result = child(path, "crash")

    assert result.returncode == 17, result.stderr

    with RuntimeInstanceLock(path):
        assert path.exists()


def test_repeated_release(tmp_path):
    lock = RuntimeInstanceLock(tmp_path / "runtime.lock")

    lock.release()
    lock.acquire()
    lock.release()
    lock.release()

    assert not lock.acquired


def test_lock_file_preserved(tmp_path):
    path = tmp_path / "runtime.lock"

    with RuntimeInstanceLock(path):
        assert path.exists()

    assert path.exists()
