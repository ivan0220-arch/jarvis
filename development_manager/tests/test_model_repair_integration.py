import json
import os

import pytest

from development_manager.tests.test_model_manager_integration import (
    make_env, approve, Capability, Mode, ModelSelectionRequest,
)
from development_manager.tests.test_autonomous_repair import (
    ProbeBackend, make_request, PATH, REVISION,
    TEST_ID, FAIL, PASS,
)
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
from development_manager.execution.podman_sandbox_backend import (
    PodmanSandboxBackend,
)


SELECTION = ModelSelectionRequest(
    Capability.CODE,
    context_tokens=2048,
    allowed_modes=(Mode.CLOUD,),
)


def configure_model(env):
    def answer():
        prompt = env.adapter.prompts[-1]
        value = 42 if TEST_ID in prompt else 41

        env.adapter.text = json.dumps({
            "summary": "Correct implementation",
            "changes": [{
                "path": PATH,
                "content": f"def value():\n    return {value}\n",
            }],
        })

    env.adapter.on_complete = answer


async def run_repair(env, backend):
    generator = CodeGenerationService(
        env.service,
        env.contexts,
    )

    service = AutonomousRepairService(
        generator,
        ChangeReviewService(
            AutomaticTestingService(backend)
        ),
    )

    return await service.run(
        make_request(),
        baseline_revision=REVISION,
        selection=SELECTION,
    )


def make_backend():
    if os.getenv("JARVIS_REAL_REPAIR_TEST") != "1":
        return ProbeBackend([FAIL, PASS])

    request = make_request()
    test_path = "jarvis/tests/test_example.py"

    baseline = {
        "jarvis/__init__.py": b"",
        PATH: request.targets[0].base_content.encode(),
        test_path: b"""
from jarvis.example import value

def test_value():
    assert value() == 42
""",
    }

    return PodmanSandboxBackend(
        REVISION, baseline, (test_path,)
    )


async def test_model_manager_repair(make_env):
    env = make_env(cloud=True, approval=approve)
    configure_model(env)

    result = await run_repair(env, make_backend())

    assert result.state == RepairState.READY_FOR_OWNER
    assert len(result.attempts) == 2
    assert env.adapter.calls == 2
    assert TEST_ID in env.adapter.prompts[1]
    assert "return 42" in result.proposal.changes[0].content

    usage = env.tracker.total_tokens()

    assert usage["tokens_in"] == 200
    assert usage["tokens_out"] == 100
    assert env.tracker.total_cost() > 0

    print("MODEL MANAGER REPAIR OK")
    print("TOKEN ACCOUNTING OK")
    print("OWNER REVIEW READY")


async def test_cloud_approval_denied(make_env):
    async def deny(request):
        return False

    env = make_env(cloud=True, approval=deny)
    backend = ProbeBackend([])

    result = await run_repair(env, backend)

    assert result.state == RepairState.GENERATION_FAILED
    assert env.adapter.calls == 0
    assert backend.calls == []


async def test_cloud_budget_blocked(make_env):
    env = make_env(
        cloud=True,
        approval=approve,
        budget=0.0001,
    )

    backend = ProbeBackend([])

    result = await run_repair(env, backend)

    assert result.state == RepairState.GENERATION_FAILED
    assert env.adapter.calls == 0
    assert backend.calls == []


async def test_cloud_unavailable(make_env):
    env = make_env(
        cloud=True,
        approval=approve,
        ready=False,
    )

    backend = ProbeBackend([])

    result = await run_repair(env, backend)

    assert result.state == RepairState.GENERATION_FAILED
    assert env.adapter.calls == 0
    assert backend.calls == []
