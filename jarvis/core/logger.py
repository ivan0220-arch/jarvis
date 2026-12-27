import logging
from pathlib import Path

from development_manager.config import get_settings
from development_manager.core.logging_config import configure_logger
from development_manager.core.log_reader import read_log_tail


class JarvisLogger:

    def __init__(self):
        project_dir = Path(__file__).resolve().parents[2]

        self.log_file = project_dir / "logs" / "jarvis.log"

        self.logger = configure_logger(
            logging.getLogger("jarvis"),
            self.log_file,
            level=get_settings().log_level,
            console=False,
            rotating=True,
        )

    def debug(self, message):
        self.logger.debug(message)

    def info(self, message):
        self.logger.info(message)

    def warning(self, message):
        self.logger.warning(message)

    def error(self, message):
        self.logger.error(message)

    def critical(self, message):
        self.logger.critical(message)

    def exception(self, message):
        self.logger.exception(message)

    def get_logs(self, lines=200):
        for handler in self.logger.handlers:
            handler.flush()

        if not self.log_file.exists():
            return "Журнал пока пуст."

        return "\n".join(
            read_log_tail(self.log_file, lines)
        )
