import json

from types import SimpleNamespace

import pytest

from development_manager.core.tool import ToolResult
from development_manager.execution.code_generation import (
    CodeGenerationService,
)
from development_manager.execution.autonomous_repair import (
    AutonomousRepairService, RepairState,
)
from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
)
from development_manager.execution.change_review import (
    ChangeReviewService,
)
from development_manager.intelligence.model_context import (
    ModelContextManager,
)
from development_manager.intelligence.model_catalog import (
    ModelCapability,
)

from development_manager.tests.test_autonomous_repair import (
    ProbeBackend, make_request, PATH, REVISION,
    TEST_ID, FAIL, PASS,
)


class RecordingContexts(ModelContextManager):

    def __init__(self):
        super().__init__()
        self.active = {}

    def create(self, context_id, prompt):
        result = super().create(context_id, prompt)
        self.active[context_id] = prompt
        return result

    def remove(self, context_id):
        result = super().remove(context_id)
        self.active.pop(context_id, None)
        return result


class ProbeManager:

    def __init__(self, contexts, mode="normal"):
        self.contexts = contexts
        self.mode = mode
        self.calls = []

    async def execute(
        self, context_id, selection, *, system, agent
    ):
        prompt = self.contexts.active[context_id]
        retry = TEST_ID in prompt

        self.calls.append(prompt)

        assert selection.capability == ModelCapability.CODE

        if (
            self.mode == "invalid"
            or self.mode == "invalid_retry" and retry
        ):
            text = "invalid JSON"

        else:
            value = 42 if retry else 41

            text = json.dumps({
                "summary": "Correct implementation",
                "changes": [{
                    "path": PATH,
                    "content": f"def value():\n    return {value}\n",
                }],
            })

        return SimpleNamespace(
            model_id="probe-model",
            tool_result=ToolResult(
                tool="llm",
                success=self.mode != "failure",
                output={"text": text},
            ),
        )


def setup(backend, mode="normal"):
    contexts = RecordingContexts()
    manager = ProbeManager(contexts, mode)

    generator = CodeGenerationService(
        manager, contexts
    )

    reviewer = ChangeReviewService(
        AutomaticTestingService(backend)
    )

    service = AutonomousRepairService(
        generator, reviewer
    )

    return service, manager, contexts


async def test_real_codegen_service_repair():
    backend = ProbeBackend([FAIL, PASS])
    service, manager, contexts = setup(backend)

    result = await service.run(
        make_request(),
        baseline_revision=REVISION,
    )

    assert result.state == RepairState.READY_FOR_OWNER
    assert len(manager.calls) == 2
    assert TEST_ID not in manager.calls[0]
    assert TEST_ID in manager.calls[1]
    assert "return 42" in result.proposal.changes[0].content
    assert contexts.active == {}


@pytest.mark.parametrize("mode", ["invalid", "failure"])
async def test_model_failure_cleanup(mode):
    backend = ProbeBackend([])
    service, manager, contexts = setup(backend, mode)

    result = await service.run(
        make_request(),
        baseline_revision=REVISION,
    )

    assert result.state == RepairState.GENERATION_FAILED
    assert backend.calls == []
    assert contexts.active == {}


async def test_invalid_repair_response():
    backend = ProbeBackend([FAIL])
    service, manager, contexts = setup(
        backend, "invalid_retry"
    )

    result = await service.run(
        make_request(),
        baseline_revision=REVISION,
    )

    assert result.state == RepairState.GENERATION_FAILED
    assert len(manager.calls) == 2
    assert len(backend.calls) == 1
    assert result.proposal is None
    assert contexts.active == {}
