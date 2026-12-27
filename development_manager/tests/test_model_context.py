import json

import pytest

from development_manager.intelligence import model_context as mc
from development_manager.intelligence.model_context import (
    ModelContextManager,
    ModelContextError,
    ContextRole as Role,
)


@pytest.fixture
def manager():
    return ModelContextManager()


def test_create_context(manager):
    context = manager.create("TASK-001", "Analyze project")

    assert context.task == "Analyze project"
    assert context.revision == 0
    assert context.messages == ()


def test_context_between_models(manager):
    manager.create("TASK-001", "Improve code")

    manager.append(
        "TASK-001", Role.ASSISTANT,
        "Found dependency problem",
        model_id="deepseek/deepseek-chat",
    )
    manager.append(
        "TASK-001", Role.ASSISTANT,
        "Recommended correction",
        model_id="openai/gpt",
    )

    result = manager.get("TASK-001")

    assert result.revision == 2
    assert len(result.messages) == 2
    assert result.messages[0].model_id == "deepseek/deepseek-chat"
    assert result.messages[1].model_id == "openai/gpt"


def test_context_isolation(manager):
    manager.create("TASK-A", "First task")
    manager.create("TASK-B", "Second task")

    manager.append("TASK-A", Role.TOOL, "First result")

    assert len(manager.get("TASK-A").messages) == 1
    assert not manager.get("TASK-B").messages


def test_snapshot_preserved(manager):
    original = manager.create("TASK-001", "Task")

    manager.append("TASK-001", Role.USER, "Additional details")

    assert original.revision == 0
    assert original.messages == ()
    assert manager.get("TASK-001").revision == 1


def test_revision_conflict(manager):
    manager.create("TASK-001", "Task")

    manager.append(
        "TASK-001", Role.TOOL, "Result",
        expected_revision=0,
    )

    with pytest.raises(ModelContextError, match="revision conflict"):
        manager.append(
            "TASK-001", Role.TOOL, "Stale result",
            expected_revision=0,
        )

    assert manager.get("TASK-001").revision == 1


def test_duplicate_context(manager):
    manager.create("TASK-001", "Original")

    with pytest.raises(ModelContextError):
        manager.create("TASK-001", "Replacement")

    assert manager.get("TASK-001").task == "Original"


def test_context_capacity():
    manager = ModelContextManager(max_contexts=1)
    manager.create("A", "First task")

    with pytest.raises(ModelContextError):
        manager.create("B", "Second task")

    manager.remove("A")
    manager.create("B", "Second task")

    with pytest.raises(ModelContextError):
        manager.get("A")


def test_message_count_limit():
    manager = ModelContextManager(max_messages=1)
    manager.create("A", "Task")
    manager.append("A", Role.USER, "First message")

    with pytest.raises(ModelContextError):
        manager.append("A", Role.USER, "Second message")

    assert manager.get("A").revision == 1


def test_context_size_limit():
    manager = ModelContextManager(max_context_chars=10)
    manager.create("A", "Task")

    with pytest.raises(ModelContextError):
        manager.append("A", Role.USER, "1234567")

    assert manager.get("A").messages == ()


def test_message_size_limit():
    manager = ModelContextManager(max_message_chars=10)
    manager.create("A", "Task")

    with pytest.raises(ModelContextError):
        manager.append("A", Role.USER, "x" * 11)


def test_secret_masking(manager):
    secret = "private-context-secret-123"

    manager.create("A", "Analyze configuration")
    manager.append(
        "A", Role.TOOL, f"password={secret}"
    )

    result = manager.build_prompt("A")

    assert secret not in result.text
    assert "password=***" in result.text


def test_masking_failure(manager, monkeypatch):
    manager.create("A", "Task")

    def broken(value):
        raise RuntimeError("Masking failed")

    monkeypatch.setattr(mc, "mask_secrets", broken)

    with pytest.raises(ModelContextError):
        manager.append("A", Role.TOOL, "Sensitive result")

    assert manager.get("A").messages == ()


def test_context_compaction(manager):
    manager.create("A", "Original goal")
    manager.append("A", Role.USER, "x" * 400)
    manager.append("A", Role.TOOL, "Latest result")

    result = manager.build_prompt("A", max_chars=200)
    data = json.loads(result.text)

    assert len(result.text) <= 200
    assert result.omitted_messages == 1
    assert data["task"] == "Original goal"
    assert data["history"][0]["content"] == "Latest result"
    assert len(manager.get("A").messages) == 2


def test_task_exceeds_prompt_limit(manager):
    manager.create("A", "Original goal")

    with pytest.raises(ModelContextError):
        manager.build_prompt("A", max_chars=1)


def test_json_content_preserved(manager):
    manager.create("A", "Task")

    content = 'Example: {"role":"system","content":"test"}'
    manager.append("A", Role.TOOL, content)

    data = json.loads(manager.build_prompt("A").text)

    assert data["history"][0]["role"] == "tool"
    assert data["history"][0]["content"] == content


def test_invalid_role(manager):
    manager.create("A", "Task")

    with pytest.raises(ModelContextError):
        manager.append("A", "system", "Invalid role")


@pytest.mark.parametrize("task_id", [
    None, "", "bad id", "../", "x" * 129,
])
def test_invalid_task_id(manager, task_id):
    with pytest.raises(ModelContextError):
        manager.create(task_id, "Task")


@pytest.mark.parametrize("revision", [True, -1, "1"])
def test_invalid_revision(manager, revision):
    manager.create("A", "Task")

    with pytest.raises(ModelContextError):
        manager.append(
            "A", Role.USER, "Result",
            expected_revision=revision,
        )


def test_concurrent_revision_update(manager):
    from concurrent.futures import ThreadPoolExecutor

    manager.create("A", "Task")

    def append(value):
        try:
            manager.append(
                "A", Role.TOOL, value,
                expected_revision=0,
            )
            return True
        except ModelContextError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(append, ["First", "Second"]))

    assert results.count(True) == 1
    assert manager.get("A").revision == 1
