import pytest
from unittest.mock import AsyncMock, MagicMock

from jarvis.gateway.telegram_bot import handle_text, start_command

@pytest.mark.asyncio
async def test_telegram_handle_text(monkeypatch):
    # Мокаем update и context
    update = MagicMock()
    update.message.text = "статус"
    update.message.reply_text = AsyncMock()
    
    context = MagicMock()

    # Патчим jarvis.async_process_command, чтобы он возвращал предсказуемый ответ
    from jarvis.gateway import telegram_bot
    monkeypatch.setattr(
        telegram_bot.jarvis, 
        "async_process_command",
        AsyncMock(side_effect=lambda text: f"Ответ на: {text}")
    )

    await handle_text(update, context)

    # Проверяем, что бот отправил ответ
    update.message.reply_text.assert_awaited_once_with("Ответ на: статус")

@pytest.mark.asyncio
async def test_telegram_start_command():
    update = MagicMock()
    update.message.reply_text = AsyncMock()
    context = MagicMock()

    await start_command(update, context)

    # Проверяем, что приветствие содержит имя
    args, kwargs = update.message.reply_text.call_args
    assert "J.A.R.V.I.S АКТИВИРОВАН" in args[0]


@pytest.fixture
def telegram_engine(tmp_path, monkeypatch):
    from jarvis.core.engine import JarvisEngine
    from jarvis.gateway import telegram_bot

    monkeypatch.chdir(tmp_path)

    engine = JarvisEngine()

    monkeypatch.setattr(telegram_bot, "jarvis", engine)
    monkeypatch.setattr(
        telegram_bot,
        "_is_allowed",
        AsyncMock(return_value=True),
    )

    return telegram_bot


@pytest.mark.asyncio
async def test_telegram_text_echo_tool(telegram_engine):
    update = MagicMock()
    update.message.text = "инструмент echo hello=world"
    update.message.reply_text = AsyncMock()

    context = MagicMock()

    await telegram_engine.handle_text(update, context)

    update.message.reply_text.assert_awaited_once()

    result = update.message.reply_text.await_args.args[0]

    assert "echo" in result
    assert "world" in result
    assert "Ошибка" not in result


@pytest.mark.asyncio
async def test_telegram_voice_echo_tool(telegram_engine, monkeypatch):
    update = MagicMock()
    update.message.reply_text = AsyncMock()
    update.message.voice.file_id = "test-file"
    update.message.voice.file_unique_id = "test-voice"

    voice_file = MagicMock()
    voice_file.download_to_drive = AsyncMock()

    context = MagicMock()
    context.bot.get_file = AsyncMock(return_value=voice_file)

    stt = MagicMock()
    stt.transcribe.return_value = {
        "text": "инструмент echo hello=world",
    }

    monkeypatch.setattr(telegram_engine, "stt_model", stt)

    await telegram_engine.handle_voice(update, context)

    result = update.message.reply_text.await_args.args[0]

    assert "echo" in result
    assert "world" in result
    assert "Ошибка" not in result

    context.bot.get_file.assert_awaited_once_with("test-file")
    voice_file.download_to_drive.assert_awaited_once()
    stt.transcribe.assert_called_once()
