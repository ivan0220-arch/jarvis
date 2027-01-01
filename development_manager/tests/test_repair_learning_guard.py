import pytest

from development_manager.execution.autonomous_repair import (
    AutonomousRepairService, RepairState,
)
from development_manager.execution.code_generation import (
    CodeGenerationService, CodeGenerationRequest,
    CodeGenerationResult, GenerationTarget,
)
from development_manager.execution.code_change_proposal import (
    CodeChangeProposal, ProposedFileChange, ChangeOperation,
)
from development_manager.execution.change_review import ChangeReviewService
from development_manager.execution.automatic_testing import AutomaticTestingService
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite

from development_manager.knowledge.repair_learning_guard import RepairLearningGuard
from development_manager.knowledge.learning_activity import LearningActivityJournal
from development_manager.knowledge.prevention_engine import PreventionEngine

from development_manager.tests.test_experience_retrieval import (
    env, store_env, admission_env,
    memory, save, negative, save_negative,
    search_manager, original,
)
from development_manager.tests.test_autonomous_repair import ProbeBackend, PASS

PATH = "jarvis/example.py"
REVISION = "a" * 40


class Generator(CodeGenerationService):

    def __init__(self, content):
        self.content = content
        self.calls = 0

    async def generate(self, request, selection=None):
        self.calls += 1

        proposal = CodeChangeProposal(
            task_id=request.task_id,
            summary="Learning integration test",
            changes=(
                ProposedFileChange(
                    path=PATH,
                    operation=ChangeOperation.MODIFY,
                    content=self.content,
                    base_sha256=request.targets[0].base_sha256,
                ),
            ),
        )

        return CodeGenerationResult(True, proposal)

def environment(tmp_path, memory, content=None):
    data = memory[3]
    baseline = dict(data["baseline"].files)

    if content is None:
        content = dict(data["candidate"].files)[PATH].decode("utf-8")

    suite = LinuxPytestSuite(
        REVISION,
        baseline,
        tuple(
            task.path for task in data["baseline_store"].schedule.tasks
        ),
    )

    activity = LearningActivityJournal(
        tmp_path / "repair_activity.sqlite3",
        PreventionEngine(search_manager(memory)),
        create=True,
    )

    guard = RepairLearningGuard(
        suite, memory[1]._registry, activity
    )

    error = original(memory)

    request = CodeGenerationRequest(
        task_id=error.task_id,
        instruction="Correct implementation.",
        targets=(
            GenerationTarget(
                path=PATH,
                operation=ChangeOperation.MODIFY,
                base_content=baseline[PATH].decode("utf-8"),
            ),
        ),
    )

    generator = Generator(content)
    backend = ProbeBackend([PASS])

    service = AutonomousRepairService(
        generator,
        ChangeReviewService(AutomaticTestingService(backend)),
        learning_guard=guard,
    )

    return service, request, generator, backend, error, activity


async def run(env):
    service, request, _, _, error, _ = env

    return await service.run(
        request,
        baseline_revision=REVISION,
        learning_error_id=error.error_id,
    )

async def test_new_candidate(tmp_path, memory):
    env = environment(tmp_path, memory)
    result = await run(env)

    assert result.state is RepairState.READY_FOR_OWNER
    assert len(env[3].calls) == 1


async def test_previous_success_still_tested(tmp_path, memory):
    save(memory)
    env = environment(tmp_path, memory)

    assert (await run(env)).state is RepairState.READY_FOR_OWNER
    assert len(env[3].calls) == 1
    assert env[5].metrics().revalidation_required == 1


async def test_known_failure_blocked(tmp_path, negative):
    save_negative(negative)
    env = environment(tmp_path, negative)

    result = await run(env)

    assert result.state is RepairState.BLOCKED
    assert result.attempts[-1].state == "experience_blocked"
    assert env[2].calls == 1
    assert env[3].calls == []
    assert env[5].metrics().known_failures == 1


async def test_different_candidate_allowed(tmp_path, negative):
    save_negative(negative)
    env = environment(tmp_path, negative, content="value = 43\n")

    assert (await run(env)).state is RepairState.READY_FOR_OWNER
    assert len(env[3].calls) == 1


async def test_missing_learning_identity(tmp_path, memory):
    env = environment(tmp_path, memory)

    result = await env[0].run(
        env[1], baseline_revision=REVISION
    )

    assert result.state is RepairState.BLOCKED
    assert env[2].calls == 0
    assert env[3].calls == []


async def test_unknown_error_blocked(tmp_path, memory):
    env = environment(tmp_path, memory)

    result = await env[0].run(
        env[1],
        baseline_revision=REVISION,
        learning_error_id="0" * 32,
    )

    assert result.state is RepairState.ERROR
    assert env[3].calls == []

from development_manager.knowledge.experience_record import ExperienceError
from development_manager.tests.test_experience_admission import OWNER


async def test_conflicting_candidate(tmp_path, negative, admission_env):
    save_negative(negative)

    store, admission, proposal, _ = negative
    data = admission_env[2]
    plan = admission.prepare(proposal.correction_id, **data)

    store.register(
        proposal.correction_id, plan.digest,
        owner_context=OWNER, **data,
    )

    env = environment(tmp_path, negative)
    result = await run(env)

    assert result.state is RepairState.BLOCKED
    assert env[3].calls == []
    assert env[5].metrics().conflicting_experience == 1


async def test_learning_storage_failure(tmp_path, memory, monkeypatch):
    env = environment(tmp_path, memory)

    def fail(self, *args, **kwargs):
        raise ExperienceError("Storage unavailable")

    monkeypatch.setattr(LearningActivityJournal, "assess", fail)

    result = await run(env)

    assert result.state is RepairState.ERROR
    assert env[3].calls == []


async def test_revision_mismatch(tmp_path, memory):
    env = environment(tmp_path, memory)

    result = await env[0].run(
        env[1],
        baseline_revision="b" * 40,
        learning_error_id=env[4].error_id,
    )

    assert result.state is RepairState.ERROR
    assert env[3].calls == []

import hashlib

from development_manager.execution.queued_repair_service import QueuedRepairService


def test_protected_test(tmp_path, memory):
    env = environment(tmp_path, memory)
    guard = env[0]._learning_guard

    baseline, trusted = guard.suite.learning_context()
    path = trusted[0]
    content = dict(baseline.files)[path]

    item = CodeChangeProposal(
        task_id=env[4].task_id,
        summary="Modify trusted test",
        changes=(ProposedFileChange(
            path=path,
            operation=ChangeOperation.MODIFY,
            content="# Modified test\n",
            base_sha256=hashlib.sha256(content).hexdigest(),
        ),),
    )

    with pytest.raises(ExperienceError):
        guard.assess(
            item, baseline_revision=REVISION,
            error_id=env[4].error_id,
        )


def test_wrong_original_hash(tmp_path, memory):
    env = environment(tmp_path, memory)
    guard = env[0]._learning_guard

    item = CodeChangeProposal(
        task_id=env[4].task_id,
        summary="Invalid baseline",
        changes=(ProposedFileChange(
            path=PATH,
            operation=ChangeOperation.MODIFY,
            content="value = 42",
            base_sha256="0" * 64,
        ),),
    )

    with pytest.raises(ExperienceError):
        guard.assess(
            item, baseline_revision=REVISION,
            error_id=env[4].error_id,
        )


def test_wrong_suite(tmp_path, memory):
    env = environment(tmp_path, memory)
    guard = env[0]._learning_guard

    baseline, tests = guard.suite.learning_context()

    another = LinuxPytestSuite(
        REVISION, dict(baseline.files), tests
    )

    with pytest.raises(ValueError):
        QueuedRepairService(
            None, another, None, None,
            owner_authorizer=lambda _: True,
            learning_guard=guard,
        )


async def test_wrong_task_binding(tmp_path, memory):
    env = environment(tmp_path, memory)

    from dataclasses import replace

    request = replace(env[1], task_id="OTHER-TASK")

    result = await env[0].run(
        request, baseline_revision=REVISION,
        learning_error_id=env[4].error_id,
    )

    assert result.state is RepairState.ERROR
    assert env[3].calls == []
