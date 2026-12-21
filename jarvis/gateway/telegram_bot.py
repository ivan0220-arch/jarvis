import os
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


# ============================================================
# WHITELIST (задача #190)
# ============================================================

def _allowed_ids() -> set[int]:
    """Читает список разрешённых user_id из TELEGRAM_ALLOWED_IDS.
    
    Формат: "123456789,987654321" (через запятую).
    Если переменная не задана — возвращает пустое множество
    (бот работает в открытом режиме — ТОЛЬКО для отладки).
    """
    raw = os.getenv("TELEGRAM_ALLOWED_IDS", "").strip()
    if not raw:
        return set()
    try:
        return {int(x) for x in raw.split(",") if x.strip()}
    except ValueError:
        logger.error(
            "TELEGRAM_ALLOWED_IDS содержит нечисловые значения: %r",
            raw,
        )
        return set()


async def _is_allowed(update: Update) -> bool:
    """Проверяет, разрешён ли пользователь."""
    allowed = _allowed_ids()
    if not allowed:
        logger.warning(
            "TELEGRAM_ALLOWED_IDS не задан — бот открыт для всех!"
        )
        return True

    user_id = update.effective_user.id
    if user_id not in allowed:
        logger.warning(
            "Отклонён доступ: user_id=%s username=%s",
            user_id,
            update.effective_user.username,
        )
        return False
    return True


async def _deny(update: Update) -> None:
    """Ответ на попытку доступа от неразрешённого пользователя."""
    await update.message.reply_text("⛔ Доступ запрещён.")


# ============================================================
# ОБРАБОТЧИКИ КОМАНД
# ============================================================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик /start."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    welcome_text = (
        f"=== J.A.R.V.I.S АКТИВИРОВАН ===\n"
        f"{jarvis.get_status()}\n\n"
        f"Отправьте текстовую команду или голосовое сообщение.\n"
        f"Список команд: /help"
    )
    await update.message.reply_text(welcome_text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик /help."""
    if not await _is_allowed(update):
        await _deny(update)
        return
    await update.message.reply_text(jarvis.show_help())


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик обычных текстовых сообщений."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    user_text = update.message.text
    logger.info(
        f"Telegram text от {update.effective_user.username}: {user_text}"
    )

    try:
        response = await jarvis.async_process_command(user_text)
        await send_long_message(update, response)
    except Exception as e:
        logger.error(f"Ошибка при обработке текста: {e}")
        await update.message.reply_text(f"Системная ошибка JARVIS: {e}")


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик голосовых сообщений."""
    if not await _is_allowed(update):
        await _deny(update)
        return

    global stt_model

    logger.info(f"Telegram voice от {update.effective_user.username}")

    if stt_model is None:
        await update.message.reply_text(
            "Загрузка нейросети для распознавания речи "
            "(первый раз это занимает время)..."
        )
        from jarvis.voice.speech_to_text import SpeechToText
        stt_model = SpeechToText(model_size="small")

    await update.message.reply_text("Слушаю...")

    # Скачиваем голосовое сообщение
    voice_file = await context.bot.get_file(update.message.voice.file_id)
    file_path = f"temp_voice_{update.message.voice.file_unique_id}.ogg"
    await voice_file.download_to_drive(file_path)

    try:
        # Распознаём речь
        result = stt_model.transcribe(file_path)
        text = result["text"].strip()

        if not text:
            await update.message.reply_text(
                "Не удалось распознать речь. Попробуйте ещё раз."
            )
            return

        await update.message.reply_text(
            f"Вы сказали: «{text}»\n\nJARVIS обрабатывает..."
        )

        # Передаём текст в JARVIS
        response = await jarvis.async_process_command(text)
        await send_long_message(update, response)

    except Exception as e:
        logger.error(f"Ошибка при обработке голоса: {e}")
        await update.message.reply_text(f"Ошибка распознавания: {e}")
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


async def send_long_message(update: Update, text: str):
    """Отправляет длинное сообщение, разбивая его на части."""
    try:
        if len(text) > 4000:
            for i in range(0, len(text), 4000):
                await update.message.reply_text(text[i:i + 4000])
        else:
            await update.message.reply_text(text)
    except Exception as e:
        logger.error(f"Не удалось отправить сообщение: {e}")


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
    if allowed:
        print(f"✅ Whitelist активен: {len(allowed)} user_id разрешено")
        print(f"   Разрешённые ID: {sorted(allowed)}")
    else:
        print("⚠️  ВНИМАНИЕ: TELEGRAM_ALLOWED_IDS не задан!")
        print("   Бот открыт для всех пользователей.")
        print("   Установите: $env:TELEGRAM_ALLOWED_IDS = 'ваш_user_id'")

    print("Запуск Telegram-бота JARVIS...")

    builder = Application.builder().token(token)

    if proxy_url:
        print(f"Используется прокси: {proxy_url}")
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
        for user_id in allowed:
            try:
                await application.bot.send_message(chat_id=user_id, text=text[:4000])
            except Exception as e:
                logger.error(f"Failed to send reminder to {user_id}: {e}")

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

    print("Бот запущен. Текстовые и голосовые команды активны.")
    print("Нажмите Ctrl+C для остановки.")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()