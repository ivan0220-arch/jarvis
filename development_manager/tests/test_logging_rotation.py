import logging
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace

from development_manager.core.logging_config import configure_logger
from jarvis.core import logger as logger_module


def test_log_rotation_and_retention(tmp_path):
    logger = logging.Logger("rotation-test")
    log_file = tmp_path / "rotation.log"

    try:
        configure_logger(
            logger,
            log_file,
            max_bytes=512,
            backup_count=2,
        )

        for number in range(100):
            logger.info(
                "Record-%03d %s",
                number,
                "x" * 100,
            )

        files = sorted(tmp_path.glob("rotation.log*"))

        assert {file.name for file in files} == {
            "rotation.log",
            "rotation.log.1",
            "rotation.log.2",
        }

        for file in files:
            assert file.stat().st_size <= 512

        active = log_file.read_text(encoding="utf-8")

        assert "Record-099" in active

        all_logs = "\n".join(
            file.read_text(encoding="utf-8")
            for file in files
        )

        assert "Record-000" not in all_logs
        assert "Record-099" in all_logs

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_jarvis_logger_uses_rotation(tmp_path, monkeypatch):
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

    try:
        instance = logger_module.JarvisLogger()

        assert len(logger.handlers) == 1

        handler = logger.handlers[0]

        assert isinstance(handler, RotatingFileHandler)
        assert handler.maxBytes == 5 * 1024 * 1024
        assert handler.backupCount == 5
        assert instance.log_file.exists()

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
