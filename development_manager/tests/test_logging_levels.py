import logging
import re
from types import SimpleNamespace

import pytest

from development_manager.core.logging_config import configure_logger
from jarvis.core import logger as logger_module


LEVELS = (
    "DEBUG",
    "INFO",
    "WARNING",
    "ERROR",
    "CRITICAL",
)


@pytest.mark.parametrize("level", LEVELS)
def test_jarvis_logging_levels_and_format(
    level,
    tmp_path,
    monkeypatch,
):
    logger = logging.Logger("JARVIS")

    monkeypatch.setattr(
        logger_module,
        "__file__",
        str(tmp_path / "jarvis/core/logger.py"),
    )

    monkeypatch.setattr(
        logger_module,
        "logging",
        SimpleNamespace(getLogger=lambda name: logger),
    )

    monkeypatch.setattr(
        logger_module,
        "get_settings",
        lambda: SimpleNamespace(log_level=level),
    )

    try:
        instance = logger_module.JarvisLogger()

        for name in LEVELS:
            method = getattr(instance, name.lower())
            method(f"message-{name}")

        lines = instance.log_file.read_text(
            encoding="utf-8"
        ).splitlines()

        expected = LEVELS[LEVELS.index(level):]

        assert len(lines) == len(expected)

        for line, name in zip(lines, expected):
            assert re.fullmatch(
                r"\d{4}-\d{2}-\d{2} "
                r"\d{2}:\d{2}:\d{2} \| "
                + name.ljust(8)
                + r" \| JARVIS \| message-"
                + name,
                line,
            )

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_logging_level_can_be_updated(tmp_path):
    logger = logging.getLogger(f"level-update.{tmp_path.name}")
    log_file = tmp_path / "update.log"

    try:
        configure_logger(
            logger,
            log_file,
            level="INFO",
        )

        logger.debug("hidden-debug")
        logger.info("visible-info")

        original_handlers = tuple(logger.handlers)

        configure_logger(
            logger,
            log_file,
            level="DEBUG",
        )

        logger.debug("visible-debug")

        assert tuple(logger.handlers) == original_handlers

        content = log_file.read_text(encoding="utf-8")

        assert "hidden-debug" not in content
        assert "visible-info" in content
        assert "visible-debug" in content

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
