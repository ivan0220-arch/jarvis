import asyncio
import hashlib
import json

from types import SimpleNamespace

import pytest

from development_manager.core.tool import ToolResult
from development_manager.execution.code_change_proposal import (
    ChangeOperation as Operation,
)
from development_manager.execution.code_generation import (
    CodeGenerationRequest,
    CodeGenerationError,
    CodeGenerationService,
    GenerationTarget,
    build_generation_prompt,
    parse_generated_code,
)
from development_manager.intelligence.model_catalog import ModelCapability
from development_manager.intelligence.model_selection import ModelSelectionRequest
from development_manager.intelligence.model_context import (
    ModelContextManager, ModelContextError,
)


def make_request(*targets, instruction="Implement feature"):
    return CodeGenerationRequest(
        "TASK-001",
        instruction,
        targets or (
            GenerationTarget("jarvis/example.py", Operation.CREATE),
        ),
    )


def response(path="jarvis/example.py", content="value = 42"):
    return json.dumps({
        "summary": "New feature",
        "changes": [{"path": path, "content": content}],
    })


def test_create_target():
    target = GenerationTarget("jarvis/example.py", Operation.CREATE)

    assert target.base_sha256 is None


def test_modify_target():
    target = GenerationTarget(
        "jarvis/example.py", Operation.MODIFY, "value = 1"
    )

    assert target.base_sha256 == hashlib.sha256(
        b"value = 1"
    ).hexdigest()


def test_duplicate_targets():
    with pytest.raises(CodeGenerationError):
        make_request(
            GenerationTarget("jarvis/a.py", Operation.CREATE),
            GenerationTarget("jarvis/A.py", Operation.CREATE),
        )


def test_conflicting_targets():
    with pytest.raises(CodeGenerationError):
        make_request(
            GenerationTarget("jarvis/a.py", Operation.CREATE),
            GenerationTarget("jarvis/a.py/b.py", Operation.CREATE),
        )


@pytest.mark.parametrize("path,operation,base", [
    ("../outside.py", Operation.CREATE, None),
    ("jarvis/a.py", Operation.CREATE, "old"),
    ("jarvis/a.py", Operation.MODIFY, None),
    ("jarvis/a.py", "delete", None),
])
def test_invalid_target(path, operation, base):
    with pytest.raises(ValueError):
        GenerationTarget(path, operation, base)


def test_build_prompt():
    request = make_request(
        GenerationTarget(
            "jarvis/example.py", Operation.MODIFY, "value = 1"
        )
    )

    data = json.loads(build_generation_prompt(request))

    assert data["task_id"] == request.task_id
    assert data["targets"][0]["base_content"] == "value = 1"


@pytest.mark.parametrize("source", [False, True])
def test_sensitive_input(source):
    if source:
        request = make_request(
            GenerationTarget(
                "jarvis/a.py", Operation.MODIFY,
                "password=private-secret-123",
            )
        )
    else:
        request = make_request(
            instruction="password=private-secret-123"
        )

    with pytest.raises(CodeGenerationError):
        build_generation_prompt(request)


def test_parse_create():
    proposal = parse_generated_code(response(), make_request())

    assert proposal.changes[0].operation == Operation.CREATE
    assert proposal.changes[0].content == "value = 42"


def test_parse_modify():
    target = GenerationTarget(
        "jarvis/example.py", Operation.MODIFY, "value = 1"
    )
    proposal = parse_generated_code(response(), make_request(target))

    assert proposal.changes[0].base_sha256 == target.base_sha256
    assert proposal.changes[0].operation == Operation.MODIFY


def test_target_order_preserved():
    a = GenerationTarget("jarvis/a.py", Operation.CREATE)
    b = GenerationTarget("jarvis/b.py", Operation.CREATE)

    raw = json.dumps({
        "summary": "Features",
        "changes": [
            {"path": b.path, "content": "b = 2"},
            {"path": a.path, "content": "a = 1"},
        ],
    })

    proposal = parse_generated_code(raw, make_request(a, b))

    assert [item.path for item in proposal.changes] == [a.path, b.path]


@pytest.mark.parametrize("raw", [
    "invalid-json",
    "```json\n{}\n```",
    "[]",
    '{"summary":"Test","changes":[],"extra":1}',
    '{"summary":"Test","changes":[]}',
    '{"summary":"Test","changes":[{"path":"jarvis/example.py"}]}',
    response("../outside.py"),
    response(content=123),
    '{"summary":"A","summary":"B","changes":[]}',
    response("jarvis/Example.py"),
])
def test_invalid_response(raw):
    with pytest.raises(CodeGenerationError):
        parse_generated_code(raw, make_request())


def test_duplicate_generated_targets():
    request = make_request(
        GenerationTarget("jarvis/a.py", Operation.CREATE),
        GenerationTarget("jarvis/b.py", Operation.CREATE),
    )

    raw = json.dumps({
        "summary": "Duplicate",
        "changes": [
            {"path": "jarvis/a.py", "content": "a = 1"},
            {"path": "jarvis/a.py", "content": "a = 2"},
        ],
    })

    with pytest.raises(CodeGenerationError):
        parse_generated_code(raw, request)


def test_unchanged_modification():
    request = make_request(
        GenerationTarget(
            "jarvis/example.py", Operation.MODIFY, "value = 42"
        )
    )

    with pytest.raises(CodeGenerationError):
        parse_generated_code(response(), request)


@pytest.mark.parametrize("raw", [
    r'{"summary":"Test","changes":[{"path":"jarvis/example.py","content":"\u0070assword=private-secret"}]}',
    r'{"summary":"\u0070assword=private-secret","changes":[{"path":"jarvis/example.py","content":"value=1"}]}',
])
def test_escaped_secrets_rejected(raw):
    with pytest.raises(CodeGenerationError):
        parse_generated_code(raw, make_request())


def test_oversized_response():
    with pytest.raises(CodeGenerationError):
        parse_generated_code("x" * (2 * 1024 * 1024 + 1), make_request())


class MockManager:
    def __init__(self, contexts):
        self.contexts = contexts
        self.raw = response()
        self.calls = 0
        self.context_id = None
        self.error = None
        self.failed = False

    async def execute(self, context_id, selection, **kwargs):
        self.calls += 1
        self.context_id = context_id
        self.contexts.get(context_id)

        assert selection.capability == ModelCapability.CODE
        assert kwargs["agent"] == "Developer Agent"

        if self.error:
            raise self.error

        return SimpleNamespace(
            model_id="test/gpt",
            tool_result=ToolResult(
                tool="llm",
                success=not self.failed,
                output={"text": self.raw},
            ),
        )


@pytest.fixture
def env():
    contexts = ModelContextManager()
    manager = MockManager(contexts)

    return contexts, manager, CodeGenerationService(manager, contexts)


async def test_generation_success(env):
    contexts, manager, service = env

    result = await service.generate(make_request())

    assert result.success
    assert result.proposal.changes[0].content == "value = 42"
    assert manager.calls == 1

    with pytest.raises(ModelContextError):
        contexts.get(manager.context_id)


async def test_generation_failure(env):
    contexts, manager, service = env
    manager.failed = True

    result = await service.generate(make_request())

    assert not result.success
    assert result.proposal is None
    assert manager.calls == 1

    with pytest.raises(ModelContextError):
        contexts.get(manager.context_id)


async def test_invalid_generated_response(env):
    _, manager, service = env
    manager.raw = "invalid JSON"

    result = await service.generate(make_request())

    assert not result.success
    assert manager.calls == 1


async def test_wrong_model_capability(env):
    _, manager, service = env

    result = await service.generate(
        make_request(),
        ModelSelectionRequest(ModelCapability.CHAT),
    )

    assert not result.success
    assert manager.calls == 0


async def test_generation_blocks_sensitive_input(env):
    _, manager, service = env

    result = await service.generate(
        make_request(instruction="password=private-secret")
    )

    assert not result.success
    assert manager.calls == 0


async def test_generation_cancellation(env):
    contexts, manager, service = env
    manager.error = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await service.generate(make_request())

    with pytest.raises(ModelContextError):
        contexts.get(manager.context_id)


async def test_generation_exception_no_retry(env):
    _, manager, service = env
    manager.error = RuntimeError("Model error")

    result = await service.generate(make_request())

    assert not result.success
    assert manager.calls == 1


async def test_context_capacity():
    contexts = ModelContextManager(max_contexts=1)
    contexts.create("OTHER", "Another task")

    manager = MockManager(contexts)
    service = CodeGenerationService(manager, contexts)

    result = await service.generate(make_request())

    assert not result.success
    assert manager.calls == 0
