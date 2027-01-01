import hashlib
import json
import platform
import sys

import pytest

from dataclasses import replace

from development_manager.execution.testing_hybrid_executor import HybridTestExecutor
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.knowledge.correction_reproduction import (
    CorrectionReproductionAdapter as Adapter,
)
from development_manager.knowledge.correction_snapshot import (
    CorrectionSnapshotArtifact as Artifact,
)
from development_manager.tests.test_testing_source_snapshot import schedule, PATH
from development_manager.tests.test_correction_proposal import proposal

OWNER = object()

TEST_CONTENT = b"""
from pathlib import Path
import runpy

def test_value():
    path = Path(__file__).resolve().parents[1] / "jarvis/example.py"
    assert runpy.run_path(str(path))["value"] == 42
"""


async def execute(path, snapshot):
    plan = schedule(TEST_CONTENT)
    store = Store(
        path, plan, create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    store.approve(
        snapshot.bind(plan),
        snapshot=snapshot,
        owner_context=OWNER,
    )

    await HybridTestExecutor(store, snapshot).run_all()

    return store

@pytest.mark.skipif(sys.platform != "win32", reason="Windows required")
async def test_real_correction_validation(tmp_path):
    baseline = Snapshot({
        PATH: TEST_CONTENT,
        "jarvis/example.py": b"value = 0\n",
    })

    candidate = Snapshot({
        PATH: TEST_CONTENT,
        "jarvis/example.py": b"value = 42\n",
    })

    item = replace(
        proposal(),
        baseline_digest=Artifact.digest(baseline),
        candidate_digest=Artifact.digest(candidate),
    )

    environment = hashlib.sha256(json.dumps({
        "platform": platform.platform(),
        "python": sys.version,
        "pytest": pytest.__version__,
    }, sort_keys=True).encode()).hexdigest()

    first = await execute(tmp_path / "baseline.sqlite3", baseline)

    assert first.snapshot()[0].state is State.FAILED
    print("REAL ORIGINAL FAILURE REPRODUCED")

    second = await execute(tmp_path / "candidate.sqlite3", candidate)

    assert second.snapshot()[0].state is State.PASSED
    print("REAL CORRECTION PASSED")

    original, corrected = Adapter.evaluate(
        item, first, baseline, second, candidate,
        expected_node_id=PATH + "::test_value",
        environment_digest=environment,
    )

    assert original.state.value == "failed"
    assert corrected.state.value == "passed"
    assert original.check_digest == corrected.check_digest

    print("REAL CORRECTION REPRODUCTION VERIFIED")
