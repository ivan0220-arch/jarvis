import os
from tempfile import TemporaryDirectory
import logging
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)
from telegram.request import HTTPXRequest

from development_manager.core.secret_masker import mask_secrets, SecretMaskFilter
from jarvis.core.engine import JarvisEngine
from jarvis.core.scheduler_service import SchedulerService
from jarvis.gateway.api.rate_limit import RateLimiter

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# #198: маскируем секреты во всех логах
for _h in logging.getLogger().handlers:
    _h.addFilter(SecretMaskFilter())

# Инициализируем ядро JARVIS
jarvis = JarvisEngine()

# STT-модель загружается лениво при первом голосовом сообщении
stt_model = None

MAX_VOICE_DURATION_SECONDS = 120
MAX_VOICE_SIZE_BYTES = 10 * 1024 * 1024

telegram_limiter = RateLimiter(
    max_attempts=10,
    window_seconds=60,
    block_seconds=60,
)


# ============================================================
# WHITELIST (задача #190)
# ============================================================

def _allowed_ids() -> set[int]:
    raw = os.getenv("TELEGRAM_ALLOWED_IDS", "").strip()

    if not raw:
        return set()

    try:
        allowed = {
            int(item.strip())
            for item in raw.split(",")
        }

        if not allowed or any(user_id <= 0 for user_id in allowed):
            raise ValueError("Invalid user ID")

        return allowed

    except ValueError:
        logger.error("Invalid TELEGRAM_ALLOWED_IDS configuration")
        return set()


async def _is_allowed(update: Update) -> bool:
    allowed = _allowed_ids()

    if not allowed:
        logger.warning("Telegram access denied: whitelist unavailable")
        return False

    user = update.effective_user
    chat = update.effective_chat

    if user is None or chat is None:
        return False

    if chat.type != "private":
        logger.warning("Telegram access denied: non-private chat")
        return False

    if update.message is None:
        return False

    if user.id not in allowed:
        logger.warning("Telegram access denied: unauthorized user")
        return False

    return True


async def _deny(update: Update) -> None:
    """Ответ на попытку доступа от неразрешённого пользователя."""
    if update.message is None:
        return

    await update.message.reply_text("⛔ Доступ запрещён.")


# ============================================================
# ОБРАБОТЧИКИ КОМАНД
# ============================================================

async def _check_request_rate(update: Update) -> bool:
    if update.effective_user is None or update.message is None:
        return False

    allowed, retry = telegram_limiter.consume(
        str(update.effective_user.id)
    )

    if not allowed:
        await update.message.reply_text(
            "\u0421\u043b\u0438\u0448\u043a\u043e\u043c "
            "\u043c\u043d\u043e\u0433\u043e "
            "\u0437\u0430\u043f\u0440\u043e\u0441\u043e\u0432. "
            f"\u041f\u043e\u0432\u0442\u043e\u0440 "
            f"\u0447\u0435\u0440\u0435\u0437 {retry} \u0441."
        )

    return allowed


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик /start."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    if not await _check_request_rate(update):
        return

    welcome_text = (
        f"=== J.A.R.V.I.S АКТИВИРОВАН ===\n"
        f"{jarvis.get_status()}\n\n"
        f"Отправьте текстовую команду или голосовое сообщение.\n"
        f"Список команд: /help"
    )
    await update.message.reply_text(mask_secrets(welcome_text))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик /help."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    if not await _check_request_rate(update):
        return
    await update.message.reply_text(mask_secrets(jarvis.show_help()))


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик обычных текстовых сообщений."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    if not await _check_request_rate(update):
        return

    user_text = update.message.text
    logger.info("Telegram text command received")

    try:
        response = await jarvis.async_process_command(user_text)
        await send_long_message(update, response)
    except Exception as e:
        logger.error(f"Ошибка при обработке текста: {mask_secrets(str(e))}")
        await update.message.reply_text(f"Системная ошибка JARVIS: {mask_secrets(str(e))}")


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик голосовых сообщений."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    if not await _check_request_rate(update):
        return

    voice = update.message.voice

    duration = getattr(voice, "duration", None)
    file_size = getattr(voice, "file_size", None)

    if (
        type(duration) is not int
        or not 1 <= duration <= MAX_VOICE_DURATION_SECONDS
        or type(file_size) is not int
        or not 1 <= file_size <= MAX_VOICE_SIZE_BYTES
    ):
        await update.message.reply_text(
            "\u0413\u043e\u043b\u043e\u0441\u043e\u0432\u043e\u0435 "
            "\u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0435 "
            "\u043e\u0442\u043a\u043b\u043e\u043d\u0435\u043d\u043e."
            " (120 s / 10 MB)"
        )
        return

    global stt_model

    logger.info("Telegram voice command received")

    if stt_model is None:
        await update.message.reply_text(
            "Загрузка нейросети для распознавания речи "
            "(первый раз это занимает время)..."
        )
        from jarvis.voice.speech_to_text import SpeechToText
        stt_model = SpeechToText(model_size="small")

    await update.message.reply_text("Слушаю...")

    # Скачиваем голосовое сообщение
    try:
        with TemporaryDirectory(prefix="jarvis_voice_") as temp_dir:
            file_path = os.path.join(temp_dir, "voice.ogg")

            voice_file = await context.bot.get_file(
                update.message.voice.file_id
            )

            await voice_file.download_to_drive(file_path)

            actual_size = os.path.getsize(file_path)

            if not 1 <= actual_size <= MAX_VOICE_SIZE_BYTES:
                await update.message.reply_text(
                    "\u0410\u0443\u0434\u0438\u043e\u0444\u0430\u0439\u043b "
                    "\u043e\u0442\u043a\u043b\u043e\u043d\u0435\u043d."
                )
                return

            result = stt_model.transcribe(file_path)

        text = result["text"].strip()

        if not text:
            await update.message.reply_text(
                "Не удалось распознать речь. Попробуйте ещё раз."
            )
            return

        await update.message.reply_text(
            f"Вы сказали: «{mask_secrets(text)}»\n\nJARVIS обрабатывает..."
        )

        # Передаём текст в JARVIS
        response = await jarvis.async_process_command(text)
        await send_long_message(update, response)

    except Exception as e:
        logger.error(f"Ошибка при обработке голоса: {mask_secrets(str(e))}")
        await update.message.reply_text(f"Ошибка распознавания: {mask_secrets(str(e))}")


async def send_long_message(update: Update, text: str):
    """Отправляет длинное сообщение, разбивая его на части."""
    try:
        text = mask_secrets(str(text)) or ""

        if len(text) > 4000:
            for i in range(0, len(text), 4000):
                await update.message.reply_text(text[i:i + 4000])
        else:
            await update.message.reply_text(text)
    except Exception as e:
        logger.error(f"Не удалось отправить сообщение: {mask_secrets(str(e))}")


# ============================================================
# ЗАПУСК
# ============================================================

def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    proxy_url = os.getenv("TELEGRAM_PROXY")

    if not token:
        print("ОШИБКА: Переменная окружения TELEGRAM_BOT_TOKEN не установлена.")
        print("Установите: $env:TELEGRAM_BOT_TOKEN = 'ваш_токен'")
        return

    allowed = _allowed_ids()

    if not allowed:
        print("ERROR: Configure a valid TELEGRAM_ALLOWED_IDS whitelist.")
        return

    print(f"Telegram whitelist active: {len(allowed)} authorized users")
    print("Starting JARVIS Telegram bot...")

    builder = Application.builder().token(token)

    if proxy_url:
        print("Telegram proxy configured")
        request = HTTPXRequest(
            proxy=proxy_url,
            connect_timeout=30.0,
            read_timeout=30.0,
        )
        builder = builder.request(request).get_updates_request(request)
    else:
        print("Прокси не указан (прямое подключение к Telegram API).")

    application = builder.build()

    # Регистрируем обработчики
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text)
    )
    application.add_handler(MessageHandler(filters.VOICE, handle_voice))
    
        # #158: SchedulerService — напоминания в Telegram
    async def _notify_owner(task: dict, response: str) -> None:
        allowed = _allowed_ids()
        if not allowed:
            logger.warning("Scheduler: TELEGRAM_ALLOWED_IDS пуст — некому отправлять")
            return
        text = f"⏰ Напоминание #{task['task_id']}\n\n{response}"
        text = mask_secrets(text) or ""

        for user_id in allowed:
            try:
                await application.bot.send_message(chat_id=user_id, text=text[:4000])
            except Exception as e:
                logger.error(f"Failed to send reminder to {user_id}: {mask_secrets(str(e))}")

    scheduler = SchedulerService(
        jarvis_engine=jarvis,
        db_path="development_manager/storage/data/scheduler.sqlite3",
        check_interval=30,
        on_task_done=_notify_owner,
    )

    async def _post_init(app):
        await scheduler.start()

    async def _post_shutdown(app):
        await scheduler.stop()

    application.post_init = _post_init
    application.post_shutdown = _post_shutdown

    print("Бот запущен. Текстовые и голосовые команды активны.")
    print("Scheduler: напоминания будут приходить в чат.")
    print("Нажмите Ctrl+C для остановки.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()