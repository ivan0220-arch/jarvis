from unittest.mock import Mock

import pytest

from jarvis.core.engine import JarvisEngine


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return JarvisEngine()


def test_status_command(engine):
    result = engine.process_command("статус")
    assert "J.A.R.V.I.S" in result


def test_help_command(engine):
    result = engine.process_command("помощь")
    assert "J.A.R.V.I.S" in result


def test_command_processor_alias(engine):
    result = engine.process_command("покажи статус")
    assert "J.A.R.V.I.S" in result


def test_unknown_command(engine):
    result = engine.process_command("несуществующая команда")
    assert result == "Команда не распознана."


def test_greeting_with_argument(engine):
    result = engine.process_command("привет Иван")
    assert "Иван" in result


def test_exit_command(engine):
    result = engine.process_command("выход")
    assert result == "Завершение работы."


def test_learned_command(engine):
    engine.command_learner.learn("покажи мое состояние", "статус")
    result = engine.process_command("покажи мое состояние")
    assert "J.A.R.V.I.S" in result


def test_instrument_list_command(engine):
    result = engine.process_command("инструменты")
    assert isinstance(result, str)
async def test_async_status_command(engine):
    result = await engine.async_process_command("статус")
    assert "J.A.R.V.I.S" in result


async def test_async_echo_tool(engine):
    result = await engine.async_process_command(
        "инструмент echo hello=world"
    )
    assert "echo" in result
    assert "world" in result


async def test_async_unknown_command(engine):
    result = await engine.async_process_command(
        "несуществующая команда"
    )
    assert result == "Команда не распознана."


@pytest.mark.parametrize("command", ["", " ", "...", "?!"])
async def test_empty_command_sync_async(engine, command):
    assert engine.process_command(command) == "Введите команду."
    assert await engine.async_process_command(command) == "Введите команду."


@pytest.mark.parametrize("command", [
    "статус",
    "покажи статус",
    "привет Иван",
    "выход",
])
async def test_sync_async_command_parity(engine, command):
    sync_result = engine.process_command(command)
    async_result = await engine.async_process_command(command)

    assert sync_result == async_result


async def test_async_learned_tool_command(engine):
    engine.command_learner.learn(
        "выполни эхо",
        "инструмент echo hello=world",
    )

    result = await engine.async_process_command("выполни эхо")

    assert "echo" in result
    assert "world" in result
    assert "Ошибка" not in result


async def test_sync_tool_rejected_in_running_loop(engine):
    with pytest.raises(RuntimeError, match="async_run_tool"):
        engine.run_tool("echo hello=world")


def test_sync_echo_tool(engine):
    result = engine.process_command("инструмент echo hello=world")

    assert "echo" in result
    assert "world" in result
    assert "Ошибка" not in result


async def test_async_missing_tool(engine):
    result = await engine.async_process_command(
        "инструмент nonexistent_test_tool"
    )

    assert result.startswith("Ошибка:")


def test_sync_tool_runtime_error_not_retried(engine, monkeypatch):
    calls = []

    async def failing_call(*args, **kwargs):
        calls.append(True)
        raise RuntimeError("Tool execution failed")

    monkeypatch.setattr(engine.tool_bridge, "call", failing_call)

    with pytest.raises(RuntimeError, match="Tool execution failed"):
        engine.run_tool("echo hello=world")

    assert len(calls) == 1



@pytest.mark.parametrize("command,success,recognized,exiting", [
    ("статус", True, True, False),
    ("выход", True, True, True),
    ("", False, False, False),
    ("несуществующая команда", False, False, False),
    ("запомни", False, True, False),
    ("забудь", False, True, False),
])
async def test_structured_command_outcome(
    engine, command, success, recognized, exiting
):
    sync_result = engine.process_command_result(command)
    async_result = await engine.async_process_command_result(command)

    for result in (sync_result, async_result):
        assert result.success is success
        assert result.recognized is recognized
        assert result.exit_requested is exiting
        assert (result.error is None) is success


@pytest.mark.parametrize("command,success", [
    ("инструмент echo message=Ошибка", True),
    ("инструмент nonexistent_test_tool", False),
    ("инструмент", False),
    ("инструмент scheduler action=add", False),
])
def test_structured_sync_tool_outcome(engine, command, success):
    result = engine.process_command_result(command)

    assert result.success is success
    assert result.recognized is True
    assert (result.error is None) is success


@pytest.mark.parametrize("command,success", [
    ("инструмент echo message=Ошибка", True),
    ("инструмент nonexistent_test_tool", False),
    ("инструмент", False),
    ("инструмент scheduler action=add", False),
])
async def test_structured_async_tool_outcome(engine, command, success):
    result = await engine.async_process_command_result(command)

    assert result.success is success
    assert result.recognized is True
    assert (result.error is None) is success


async def test_structured_tool_exception(engine, monkeypatch):
    async def failing_call(*args, **kwargs):
        raise RuntimeError("Tool execution failed")

    monkeypatch.setattr(engine.tool_bridge, "call", failing_call)

    result = await engine.async_process_command_result(
        "инструмент echo"
    )

    assert result.success is False
    assert result.recognized is True
    assert "Tool execution failed" in result.error
