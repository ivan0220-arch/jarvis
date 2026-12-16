import logging
from pathlib import Path

from development_manager.core.secret_masker import SecretMaskFilter


class JarvisLogger:

    def __init__(self):
        project_dir = Path(__file__).resolve().parents[2]
        log_dir = project_dir / "logs"
        log_dir.mkdir(exist_ok=True)

        self.log_file = log_dir / "jarvis.log"

        self.logger = logging.getLogger("JARVIS")
        self.logger.setLevel(logging.INFO)

        if not self.logger.handlers:
            handler = logging.FileHandler(
                self.log_file,
                encoding="utf-8"
            )

            formatter = logging.Formatter(
                "%(asctime)s | %(levelname)s | %(message)s"
            )

            handler.setFormatter(formatter)
            handler.addFilter(SecretMaskFilter())
            self.logger.addHandler(handler)

    def info(self, message):
        self.logger.info(message)

    def warning(self, message):
        self.logger.warning(message)

    def error(self, message):
        self.logger.error(message)

    def exception(self, message):
        self.logger.exception(message)

    def get_logs(self):
        for handler in self.logger.handlers:
            handler.flush()

        if not self.log_file.exists():
            return "Журнал пока пуст."

        return self.log_file.read_text(encoding="utf-8")