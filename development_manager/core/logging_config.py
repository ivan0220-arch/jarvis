import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from development_manager.config import get_settings
from development_manager.core.secret_masker import SecretMaskFilter


def _protect_handler(handler: logging.Handler) -> None:
    if not any(
        isinstance(item, SecretMaskFilter)
        for item in handler.filters
    ):
        handler.addFilter(SecretMaskFilter())


def setup_logging() -> logging.Logger:
    settings = get_settings()

    log_dir = Path(__file__).resolve().parents[1] / "storage" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("development_manager")
    logger.setLevel(settings.log_level)
    logger.propagate = False

    if logger.handlers:
        for handler in logger.handlers:
            _protect_handler(handler)

        return logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    _protect_handler(console_handler)

    file_handler = RotatingFileHandler(
        log_dir / "development_manager.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    _protect_handler(file_handler)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    return logger
