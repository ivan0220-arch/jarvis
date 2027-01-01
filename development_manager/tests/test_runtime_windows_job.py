import os
import subprocess
import sys
import time

from pathlib import Path

import psutil
import pytest

from development_manager.execution.runtime_windows_job import (
    WindowsRuntimeJob,
    attach_current_process,
)


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Job Objects required",
)

MODULE = (
    Path(__file__).resolve().parents[1]
    / "execution"
    / "runtime_windows_job.py"
)

PROGRAM = """
import os
import runpy
import subprocess
import sys
import time

from pathlib import Path

module = runpy.run_path(sys.argv[1])
module["attach_current_process"](sys.argv[2])

child = subprocess.Popen([
    sys.executable, "-I", "-B", "-c",
    "import time; time.sleep(60)"
])

ready = Path(sys.argv[3])
temp = ready.with_suffix(".tmp")

temp.write_text(f"{os.getpid()} {child.pid}")
temp.replace(ready)

time.sleep(60)
"""


def launch(job, ready):
    return subprocess.Popen(
        [
            sys.executable, "-I", "-B", "-c", PROGRAM,
            str(MODULE), job.name, str(ready),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_ready(process, ready):
    deadline = time.monotonic() + 10

    while not ready.exists():
        assert process.poll() is None, "Process exited early"
        assert time.monotonic() < deadline, "Startup timeout"
        time.sleep(0.02)

    return tuple(
        psutil.Process(int(pid))
        for pid in ready.read_text().split()
    )


def test_unique_jobs():
    with WindowsRuntimeJob() as first:
        with WindowsRuntimeJob() as second:
            assert first.name != second.name


def test_close_job():
    job = WindowsRuntimeJob()

    assert not job.closed

    job.close()
    job.close()

    assert job.closed


@pytest.mark.parametrize("name", [None, "invalid"])
def test_invalid_job_name(name):
    with pytest.raises(ValueError):
        attach_current_process(name)


def test_close_terminates_process_tree(tmp_path):
    ready = tmp_path / "ready.txt"

    with WindowsRuntimeJob() as job:
        process = launch(job, ready)

        try:
            root, child = wait_ready(process, ready)

            job.close()

            process.wait(timeout=10)

            root.wait(timeout=10)
            child.wait(timeout=10)

        finally:
            job.close()

            if process.poll() is None:
                process.kill()

            process.wait(timeout=10)


def test_owner_crash_terminates_tree(tmp_path):
    ready = tmp_path / "ready.txt"
    crash = tmp_path / "crash.txt"

    owner = """
import os
import runpy
import subprocess
import sys
import time

from pathlib import Path

module = runpy.run_path(sys.argv[1])
job = module["WindowsRuntimeJob"]()

subprocess.Popen([
    sys.executable, "-I", "-B", "-c",
    sys.argv[2], sys.argv[1], job.name, sys.argv[3],
], stdin=subprocess.DEVNULL,
   stdout=subprocess.DEVNULL,
   stderr=subprocess.DEVNULL)

deadline = time.monotonic() + 20

while not Path(sys.argv[4]).exists():
    if time.monotonic() > deadline:
        raise SystemExit(2)
    time.sleep(0.02)

os._exit(17)
"""

    process = subprocess.Popen(
        [
            sys.executable, "-I", "-B", "-c", owner,
            str(MODULE), PROGRAM, str(ready), str(crash),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        root, child = wait_ready(process, ready)

        crash.write_text("CRASH")

        assert process.wait(timeout=10) == 17

        root.wait(timeout=10)
        child.wait(timeout=10)

    finally:
        if process.poll() is None:
            process.kill()

        process.wait(timeout=10)
