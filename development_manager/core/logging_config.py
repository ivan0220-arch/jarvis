import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import RLock

from development_manager.config import get_settings
from development_manager.core.secret_masker import SecretMaskFilter


_LOGGING_LOCK = RLock()


def _protect_handler(handler: logging.Handler) -> None:
    if not any(
        isinstance(item, SecretMaskFilter)
        for item in handler.filters
    ):
        handler.addFilter(SecretMaskFilter())


def configure_logger(
    logger: logging.Logger,
    log_file: Path,
    *,
    level: int | str = "INFO",
    console: bool = False,
    rotating: bool = True,
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
    fmt: str = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt: str | None = "%Y-%m-%d %H:%M:%S",
) -> logging.Logger:

    with _LOGGING_LOCK:
        logger.setLevel(level)
        logger.propagate = False

        log_file = Path(log_file)
        log_file.parent.mkdir(parents=True, exist_ok=True)

        if logger.handlers:
            for handler in logger.handlers:
                _protect_handler(handler)

            return logger

        formatter = logging.Formatter(
            fmt=fmt,
            datefmt=datefmt,
        )

        handlers = []

        try:
            if console:
                handlers.append(logging.StreamHandler())

            if rotating:
                file_handler = RotatingFileHandler(
                    log_file,
                    maxBytes=max_bytes,
                    backupCount=backup_count,
                    encoding="utf-8",
                )
            else:
                file_handler = logging.FileHandler(
                    log_file,
                    encoding="utf-8",
                )

            handlers.append(file_handler)

            for handler in handlers:
                handler.setFormatter(formatter)
                _protect_handler(handler)

            for handler in handlers:
                logger.addHandler(handler)

        except Exception:
            for handler in handlers:
                logger.removeHandler(handler)
                handler.close()

            raise

        return logger


def setup_logging() -> logging.Logger:
    settings = get_settings()

    log_dir = (
        Path(__file__).resolve().parents[1]
        / "storage"
        / "logs"
    )

    return configure_logger(
        logging.getLogger("development_manager"),
        log_dir / "development_manager.log",
        level=settings.log_level,
        console=True,
        rotating=True,
    )
