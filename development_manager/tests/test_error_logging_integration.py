import asyncio
import logging
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.logging_config import configure_logger
from development_manager.core.tool import Tool, ToolResult
from development_manager.execution.workflow_engine import (
    Workflow,
    WorkflowEngine,
    WorkflowStep,
)
from jarvis.core import logger as logger_module
from jarvis.gateway.api import server


SECRET = "private-internal-diagnostic-secret"


@pytest.mark.parametrize(
    "mode",
    ["exception", "failure", "timeout"],
)
async def test_workflow_error_diagnostics(
    mode,
    tools,
    orchestrator_component,
    tmp_path,
    monkeypatch,
):
    class DiagnosticProbe(Tool):
        name = "diagnostic_probe"

        async def run(self, request):
            if mode == "timeout":
                await asyncio.Event().wait()

            if mode == "exception":
                raise RuntimeError(SECRET)

            return ToolResult(
                tool=self.name,
                success=False,
                error=SECRET,
            )

    tools.register(DiagnosticProbe())

    logger = logging.Logger("diagnostic-test")
    log_file = tmp_path / "diagnostic.log"

    configure_logger(logger, log_file)

    monkeypatch.setattr(tools, "_logger", logger)

    app = Application()
    app.registry.register(orchestrator_component)

    await app.start()

    try:
        engine = WorkflowEngine(
            orchestrator_component.orchestrator,
            timeout_seconds=0.1 if mode == "timeout" else 10,
        )

        monkeypatch.setattr(engine, "_logger", logger)

        result = await engine.run(
            Workflow(
                workflow_id="DIAGNOSTIC-WORKFLOW",
                steps=[
                    WorkflowStep(
                        agent_name="Developer Agent",
                        task=AgentTask(
                            task_id="DIAGNOSTIC-TASK",
                            description="Diagnose operation",
                            context={
                                "tool": "diagnostic_probe",
                            },
                        ),
                    ),
                ],
            )
        )

        assert result.success is False

        content = log_file.read_text(encoding="utf-8")

        assert SECRET not in content
        assert "DIAGNOSTIC-WORKFLOW" in content
        assert "DIAGNOSTIC-TASK" in content
        assert "Workflow failed" in content

        if mode == "timeout":
            assert "timed out" in content
        elif mode == "exception":
            assert "RuntimeError" in content
            assert "diagnostic_probe" in content
        else:
            assert "reported failure" in content

    finally:
        await app.stop()

        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_api_errors_reach_protected_log(tmp_path, monkeypatch):
    logger = logging.getLogger("jarvis")

    previous_handlers = tuple(logger.handlers)
    previous_level = logger.level
    previous_propagate = logger.propagate

    for handler in previous_handlers:
        logger.removeHandler(handler)

    monkeypatch.setattr(
        logger_module,
        "__file__",
        str(tmp_path / "jarvis/core/logger.py"),
    )

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    try:
        with TestClient(server.app) as client:
            monkeypatch.setattr(
                server.kb,
                "list_recent",
                Mock(side_effect=RuntimeError(SECRET)),
            )

            response = client.get("/api/tasks")

            assert response.status_code == 500
            assert SECRET not in response.text

        log_file = tmp_path / "logs/jarvis.log"
        content = log_file.read_text(encoding="utf-8")

        assert "Unhandled API exception" in content
        assert "RuntimeError" in content
        assert SECRET not in content

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()

        for handler in previous_handlers:
            logger.addHandler(handler)

        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
