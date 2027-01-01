import pytest

from development_manager.execution.testing_report_renderer import (
    TestReportRenderer as Renderer,
)
from development_manager.execution.testing_report import (
    TestReportBuilder as Builder,
)
from development_manager.execution.testing_release_quality import (
    ReleaseQualityGate as Gate,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.tests.test_testing_diagnostics import (
    environment, mark,
)
from development_manager.tests.test_testing_release_quality import (
    prepare, setup, env, performance_env,
)


def test_execution_report(tmp_path):
    execution = environment(tmp_path)
    mark(execution, State.PASSED)

    report = Builder.build(*execution)
    text = Renderer.render(report)

    assert "JARVIS TEST EXECUTION REPORT" in text
    assert "passed: 1" in text
    assert report.digest in text
    assert report.execution_digest in text


def test_pending_report(tmp_path):
    report = Builder.build(*environment(tmp_path))
    text = Renderer.render(report)

    assert "queued: 1" in text
    assert "Verified passed cases: 0" in text


def test_unapproved_report(tmp_path):
    report = Builder.build(
        *environment(tmp_path, approved=False)
    )

    assert "Approved: False" in Renderer.render(report)

def test_failed_report(tmp_path):
    execution = environment(tmp_path)

    mark(execution, State.FAILED)

    report = Builder.build(*execution)

    assert "failed: 1" in Renderer.render(report)


def test_ready_quality_report(setup, performance_env):
    data = prepare(setup, performance_env)
    report = Gate.evaluate(**data)
    text = Renderer.render_quality(report)

    assert "Decision: ready_for_owner" in text
    assert "Testing passed: True" in text
    assert "Performance passed: True" in text
    assert report.digest in text


def test_blocked_quality_report(setup, performance_env):
    data = prepare(
        setup, performance_env, state=State.FAILED
    )

    report = Gate.evaluate(**data)
    text = Renderer.render_quality(report)

    assert "Decision: blocked" in text
    assert "Performance: not verified" in text
    assert "BLOCKING REASONS" in text


def test_invalid_report():
    with pytest.raises(TypeError):
        Renderer.render(object())

    with pytest.raises(TypeError):
        Renderer.render_quality(object())
