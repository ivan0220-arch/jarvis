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

    # Патчим jarvis.process_command, чтобы он возвращал предсказуемый ответ
    from jarvis.gateway import telegram_bot
    monkeypatch.setattr(
        telegram_bot.jarvis, 
        "process_command", 
        lambda text: f"Ответ на: {text}"
    )

    await handle_text(update, context)

    # Проверяем, что бот отправил ответ
    update.message.reply_text.assert_called_once_with("Ответ на: статус")

@pytest.mark.asyncio
async def test_telegram_start_command():
    update = MagicMock()
    update.message.reply_text = AsyncMock()
    context = MagicMock()

    await start_command(update, context)

    # Проверяем, что приветствие содержит имя
    args, kwargs = update.message.reply_text.call_args
    assert "J.A.R.V.I.S АКТИВИРОВАН" in args[0]