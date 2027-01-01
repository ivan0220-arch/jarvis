import sys

import pytest

from development_manager.execution.testing_pipeline import TestingPipeline
from development_manager.execution.testing_history_store import (
    TestHistoryStore as History,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.execution.testing_hybrid_executor import (
    HybridTestExecutor,
)
from development_manager.tests.test_testing_diagnostics import (
    environment, mark,
)


@pytest.fixture
def env(tmp_path):
    store, snapshot = environment(tmp_path)

    history = History(
        tmp_path / "history.sqlite3", create=True
    )

    pipeline = TestingPipeline(store, snapshot, history)

    return pipeline, store, snapshot, history


@pytest.mark.skipif(sys.platform != "win32", reason="Windows required")
async def test_real_pipeline(env):
    pipeline, store, snapshot, history = env

    result = await pipeline.run()

    assert result.passed_files == 1
    assert result.passed_cases == result.total_cases
    assert len(history.list_recent()) == 1

    print("REAL PIPELINE EXECUTION OK")
    print("AUTOMATIC TEST HISTORY OK")

    repeated = await pipeline.run()

    assert repeated.digest == result.digest
    assert len(history.list_recent()) == 1

    print("DUPLICATE EXECUTION BLOCKED")
    print("PIPELINE REPORT OK")


async def test_history_recovery(env):
    pipeline, store, snapshot, history = env

    mark((store, snapshot), State.PASSED)

    assert history.list_recent() == ()

    await pipeline.run()

    assert len(history.list_recent()) == 1

async def test_unapproved(tmp_path):
    store, snapshot = environment(tmp_path, approved=False)
    history = History(tmp_path / "history.sqlite3", create=True)

    pipeline = TestingPipeline(store, snapshot, history)

    with pytest.raises(PermissionError):
        await pipeline.run()

    assert history.list_recent() == ()


async def test_interrupted_execution(env, monkeypatch):
    pipeline, store, snapshot, history = env

    async def interrupted(self):
        mark((store, snapshot), State.PASSED)
        raise RuntimeError("Simulated interruption")

    monkeypatch.setattr(
        HybridTestExecutor, "run_next", interrupted
    )

    with pytest.raises(RuntimeError):
        await pipeline.run()

    assert len(history.list_recent()) == 1
    assert pipeline.report().passed_files == 1


async def test_infrastructure_error(env):
    pipeline, store, snapshot, history = env

    mark((store, snapshot), State.ERROR)

    report = await pipeline.run()

    assert report.counts["error"] == 1
    assert len(history.list_recent()) == 1


def test_offline_report(env):
    pipeline, store, snapshot, history = env

    assert pipeline.report().counts["queued"] == 1
    assert "queued: 1" in pipeline.render()
    assert history.list_recent() == ()
