import logging
from concurrent.futures import ThreadPoolExecutor

from development_manager.core.logging_config import configure_logger
from development_manager.core.secret_masker import SecretMaskFilter


def test_concurrent_logging_initialization(tmp_path):
    logger = logging.Logger("integration-logging")
    log_file = tmp_path / "integration.log"

    def initialize(_):
        return configure_logger(
            logger,
            log_file,
            console=True,
        )

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(initialize, range(50)))

        assert all(result is logger for result in results)
        assert len(logger.handlers) == 2
        assert logger.propagate is False

        for handler in logger.handlers:
            assert sum(
                isinstance(item, SecretMaskFilter)
                for item in handler.filters
            ) == 1

        logger.info("Unique integration message")

        for handler in logger.handlers:
            handler.flush()

        content = log_file.read_text(encoding="utf-8")

        assert content.count("Unique integration message") == 1

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_loggers_keep_separate_files(tmp_path):
    first = logging.Logger("first-component")
    second = logging.Logger("second-component")

    first_file = tmp_path / "first.log"
    second_file = tmp_path / "second.log"

    try:
        configure_logger(first, first_file)
        configure_logger(second, second_file)

        first.info("First component message")
        second.info("Second component message")

        assert "First component message" in first_file.read_text(
            encoding="utf-8"
        )

        assert "Second component message" not in first_file.read_text(
            encoding="utf-8"
        )

        assert "Second component message" in second_file.read_text(
            encoding="utf-8"
        )

        assert "First component message" not in second_file.read_text(
            encoding="utf-8"
        )

    finally:
        for logger in (first, second):
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()
