import pytest
from unittest.mock import AsyncMock, MagicMock

from jarvis.gateway.telegram_bot import handle_text, start_command

@pytest.mark.asyncio
async def test_telegram_handle_text(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")
    # Мокаем update и context
    update = MagicMock()
    update.effective_user.id = 12345
    update.effective_chat.type = "private"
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
async def test_telegram_start_command(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")
    update = MagicMock()
    update.effective_user.id = 12345
    update.effective_chat.type = "private"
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
    update.message.voice.duration = 5
    update.message.voice.file_size = 5
    update.message.voice.file_unique_id = "test-voice"

    voice_file = MagicMock()
    voice_file.download_to_drive = AsyncMock(
        side_effect=_write_voice_fixture,
    )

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


@pytest.mark.parametrize(
    "allowed_ids",
    [None, "", "invalid", "12345,invalid", "12345,-1"],
)
async def test_telegram_invalid_whitelist_denies(
    monkeypatch, allowed_ids
):
    from jarvis.gateway import telegram_bot

    if allowed_ids is None:
        monkeypatch.delenv("TELEGRAM_ALLOWED_IDS", raising=False)
    else:
        monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", allowed_ids)

    update = MagicMock()
    update.effective_user.id = 12345
    update.effective_chat.type = "private"

    assert await telegram_bot._is_allowed(update) is False


@pytest.mark.parametrize(
    "chat_type",
    ["group", "supergroup", "channel"],
)
async def test_telegram_denies_nonprivate_chat(monkeypatch, chat_type):
    from jarvis.gateway import telegram_bot

    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")

    update = MagicMock()
    update.effective_user.id = 12345
    update.effective_chat.type = chat_type

    assert await telegram_bot._is_allowed(update) is False


async def test_telegram_denies_missing_user(monkeypatch):
    from jarvis.gateway import telegram_bot

    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")

    update = MagicMock()
    update.effective_user = None
    update.effective_chat.type = "private"

    assert await telegram_bot._is_allowed(update) is False


async def test_telegram_allows_authorized_private_user(monkeypatch):
    from jarvis.gateway import telegram_bot

    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")

    update = MagicMock()
    update.effective_user.id = 12345
    update.effective_chat.type = "private"

    assert await telegram_bot._is_allowed(update) is True


async def test_telegram_masks_long_messages():
    from jarvis.gateway import telegram_bot

    update = MagicMock()
    update.message.reply_text = AsyncMock()

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"
    message = "x" * 3998 + " " + secret

    await telegram_bot.send_long_message(update, message)

    result = "".join(
        call.args[0]
        for call in update.message.reply_text.await_args_list
    )

    assert secret not in result
    assert "jvs_***" in result


async def test_telegram_masks_text_exception(monkeypatch):
    from jarvis.gateway import telegram_bot

    secret = "private-telegram-error-123"

    monkeypatch.setattr(
        telegram_bot,
        "_is_allowed",
        AsyncMock(return_value=True),
    )

    monkeypatch.setattr(
        telegram_bot.jarvis,
        "async_process_command",
        AsyncMock(side_effect=RuntimeError(f"password={secret}")),
    )

    update = MagicMock()
    update.message.text = "test"
    update.message.reply_text = AsyncMock()

    await telegram_bot.handle_text(update, MagicMock())

    result = update.message.reply_text.await_args.args[0]

    assert secret not in result


@pytest.mark.parametrize(
    "command,method",
    [
        ("start_command", "get_status"),
        ("help_command", "show_help"),
    ],
)
async def test_telegram_masks_command_response(
    monkeypatch, command, method
):
    from jarvis.gateway import telegram_bot

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    monkeypatch.setattr(
        telegram_bot,
        "_is_allowed",
        AsyncMock(return_value=True),
    )

    monkeypatch.setattr(
        telegram_bot.jarvis,
        method,
        lambda: f"Status: {secret}",
    )

    update = MagicMock()
    update.message.reply_text = AsyncMock()

    await getattr(telegram_bot, command)(update, MagicMock())

    result = update.message.reply_text.await_args.args[0]

    assert secret not in result


async def test_telegram_masks_voice_transcript(
    telegram_engine, monkeypatch
):
    secret = "private-voice-password-123"

    update = MagicMock()
    update.message.reply_text = AsyncMock()
    update.message.voice.file_id = "test-file"
    update.message.voice.duration = 5
    update.message.voice.file_size = 5
    update.message.voice.file_unique_id = "test-voice"

    voice_file = MagicMock()
    voice_file.download_to_drive = AsyncMock(
        side_effect=_write_voice_fixture,
    )

    context = MagicMock()
    context.bot.get_file = AsyncMock(return_value=voice_file)

    stt = MagicMock()
    stt.transcribe.return_value = {
        "text": f"password={secret}"
    }

    monkeypatch.setattr(telegram_engine, "stt_model", stt)

    monkeypatch.setattr(
        telegram_engine.jarvis,
        "async_process_command",
        AsyncMock(return_value="OK"),
    )

    await telegram_engine.handle_voice(update, context)

    messages = [
        call.args[0]
        for call in update.message.reply_text.await_args_list
    ]

    assert all(secret not in message for message in messages)

    telegram_engine.jarvis.async_process_command.assert_awaited_once_with(
        f"password={secret}"
    )


def make_voice_security_update():
    update = MagicMock()
    update.message.reply_text = AsyncMock()
    update.message.voice.file_id = "test-file"
    update.message.voice.duration = 5
    update.message.voice.file_size = 5
    update.message.voice.file_unique_id = "same-voice"

    voice_file = MagicMock()
    voice_file.download_to_drive = AsyncMock(
        side_effect=_write_voice_fixture,
    )

    context = MagicMock()
    context.bot.get_file = AsyncMock(return_value=voice_file)

    return update, context, voice_file


async def test_voice_does_not_overwrite_existing_file(
    telegram_engine, tmp_path, monkeypatch
):
    from pathlib import Path

    existing = tmp_path / "temp_voice_same-voice.ogg"
    existing.write_bytes(b"existing-data")

    update, context, voice_file = make_voice_security_update()

    downloaded = []

    async def download(path):
        path = Path(path)
        path.write_bytes(b"voice-data")
        downloaded.append(path)

    voice_file.download_to_drive.side_effect = download

    stt = MagicMock()
    stt.transcribe.return_value = {"text": "test"}

    monkeypatch.setattr(telegram_engine, "stt_model", stt)
    monkeypatch.setattr(
        telegram_engine.jarvis,
        "async_process_command",
        AsyncMock(return_value="OK"),
    )

    await telegram_engine.handle_voice(update, context)

    assert existing.read_bytes() == b"existing-data"
    assert downloaded[0] != existing
    assert not downloaded[0].exists()


async def test_voice_cleans_partial_download(
    telegram_engine, monkeypatch
):
    from pathlib import Path

    update, context, voice_file = make_voice_security_update()
    downloaded = []

    async def broken_download(path):
        path = Path(path)
        path.write_bytes(b"partial-data")
        downloaded.append(path)

        raise OSError("Download failed")

    voice_file.download_to_drive.side_effect = broken_download

    monkeypatch.setattr(telegram_engine, "stt_model", MagicMock())

    await telegram_engine.handle_voice(update, context)

    assert len(downloaded) == 1
    assert not downloaded[0].exists()


async def test_voice_cleans_failed_transcription(
    telegram_engine, monkeypatch
):
    from pathlib import Path

    update, context, voice_file = make_voice_security_update()
    downloaded = []

    async def download(path):
        path = Path(path)
        path.write_bytes(b"voice-data")
        downloaded.append(path)

    voice_file.download_to_drive.side_effect = download

    stt = MagicMock()
    stt.transcribe.side_effect = RuntimeError("Transcription failed")

    monkeypatch.setattr(telegram_engine, "stt_model", stt)

    await telegram_engine.handle_voice(update, context)

    assert len(downloaded) == 1
    assert not downloaded[0].exists()


async def _write_voice_fixture(path):
    from pathlib import Path

    Path(path).write_bytes(b"voice")


@pytest.mark.parametrize(
    "duration,size",
    [
        (121, 5),
        (None, 5),
        (0, 5),
        (5, 10 * 1024 * 1024 + 1),
        (5, None),
        (5, -1),
    ],
)
async def test_voice_rejects_invalid_metadata(
    telegram_engine, monkeypatch, duration, size
):
    update, context, voice_file = make_voice_security_update()

    update.message.voice.duration = duration
    update.message.voice.file_size = size

    stt = MagicMock()
    monkeypatch.setattr(telegram_engine, "stt_model", stt)

    await telegram_engine.handle_voice(update, context)

    context.bot.get_file.assert_not_awaited()
    stt.transcribe.assert_not_called()


async def test_voice_rejects_oversized_download(
    telegram_engine, monkeypatch
):
    from pathlib import Path

    update, context, voice_file = make_voice_security_update()

    downloaded = []

    async def download(path):
        path = Path(path)
        downloaded.append(path)

        with path.open("wb") as file:
            file.truncate(10 * 1024 * 1024 + 1)

    voice_file.download_to_drive.side_effect = download

    stt = MagicMock()
    monkeypatch.setattr(telegram_engine, "stt_model", stt)

    await telegram_engine.handle_voice(update, context)

    stt.transcribe.assert_not_called()
    assert len(downloaded) == 1
    assert not downloaded[0].exists()


async def test_telegram_rate_limits_commands(monkeypatch):
    from jarvis.gateway import telegram_bot
    from jarvis.gateway.api.rate_limit import RateLimiter

    limiter = RateLimiter(max_attempts=2)

    monkeypatch.setattr(
        telegram_bot,
        "telegram_limiter",
        limiter,
        raising=False,
    )

    monkeypatch.setattr(
        telegram_bot,
        "_is_allowed",
        AsyncMock(return_value=True),
    )

    execute = AsyncMock(return_value="OK")

    monkeypatch.setattr(
        telegram_bot.jarvis,
        "async_process_command",
        execute,
    )

    update = MagicMock()
    update.effective_user.id = 12345
    update.message.text = "test"
    update.message.reply_text = AsyncMock()

    for _ in range(4):
        await telegram_bot.handle_text(update, MagicMock())

    assert execute.await_count == 2


async def test_telegram_denied_user_does_not_consume(monkeypatch):
    from jarvis.gateway import telegram_bot

    limiter = MagicMock()

    monkeypatch.setattr(
        telegram_bot,
        "telegram_limiter",
        limiter,
        raising=False,
    )

    monkeypatch.setattr(
        telegram_bot,
        "_is_allowed",
        AsyncMock(return_value=False),
    )

    update = MagicMock()
    update.message.reply_text = AsyncMock()

    await telegram_bot.handle_text(update, MagicMock())

    limiter.consume.assert_not_called()


@pytest.fixture
def telegram_startup_mock(monkeypatch):
    from jarvis.gateway import telegram_bot

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_IDS", "12345")
    monkeypatch.delenv("TELEGRAM_PROXY", raising=False)

    application = MagicMock()
    application.bot.send_message = AsyncMock()

    builder = MagicMock()
    builder.token.return_value = builder
    builder.request.return_value = builder
    builder.get_updates_request.return_value = builder
    builder.build.return_value = application

    factory = MagicMock()
    factory.builder.return_value = builder

    scheduler_factory = MagicMock()
    request_factory = MagicMock()

    monkeypatch.setattr(telegram_bot, "Application", factory)
    monkeypatch.setattr(
        telegram_bot, "SchedulerService", scheduler_factory
    )
    monkeypatch.setattr(
        telegram_bot, "HTTPXRequest", request_factory
    )

    return (
        telegram_bot,
        application,
        factory,
        scheduler_factory,
        request_factory,
    )


def test_telegram_polling_starts_once(telegram_startup_mock):
    bot, application, _, _, _ = telegram_startup_mock

    bot.main()

    application.run_polling.assert_called_once()


def test_telegram_proxy_credentials_not_printed(
    telegram_startup_mock, monkeypatch, capsys
):
    bot, _, _, _, request_factory = telegram_startup_mock

    secret = "private-proxy-password"
    proxy = f"http://user:{secret}@127.0.0.1:8080"

    monkeypatch.setenv("TELEGRAM_PROXY", proxy)

    bot.main()

    output = capsys.readouterr().out

    assert secret not in output
    assert request_factory.call_args.kwargs["proxy"] == proxy


async def test_telegram_scheduler_masks_notification(
    telegram_startup_mock
):
    bot, application, _, scheduler_factory, _ = telegram_startup_mock

    bot.main()

    callback = scheduler_factory.call_args.kwargs["on_task_done"]

    secret = "jvs_abcdefghijklmnopqrstuvwxyz123456"

    await callback(
        {"task_id": "test-task"},
        f"Result: {secret}",
    )

    result = application.bot.send_message.await_args.kwargs

    assert result["chat_id"] == 12345
    assert secret not in result["text"]


def test_telegram_startup_requires_whitelist(
    telegram_startup_mock, monkeypatch
):
    bot, application, factory, _, _ = telegram_startup_mock

    monkeypatch.delenv("TELEGRAM_ALLOWED_IDS", raising=False)

    bot.main()

    factory.builder.assert_not_called()
    application.run_polling.assert_not_called()
