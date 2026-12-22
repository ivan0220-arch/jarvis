import io
import logging
from types import SimpleNamespace

from development_manager.core import logging_config
from development_manager.core.secret_masker import SecretMaskFilter


def test_setup_logging_masks_console_and_file(
    tmp_path, monkeypatch, capsys
):
    logger = logging.Logger("development_manager")

    monkeypatch.setattr(
        logging_config,
        "__file__",
        str(tmp_path / "development_manager/core/logging_config.py"),
    )

    monkeypatch.setattr(
        logging_config,
        "get_settings",
        lambda: SimpleNamespace(log_level="INFO"),
    )

    monkeypatch.setattr(
        logging_config,
        "logging",
        SimpleNamespace(
            getLogger=lambda name: logger,
            Formatter=logging.Formatter,
            StreamHandler=logging.StreamHandler,
        ),
    )

    secret = "private-logging-secret-123"

    try:
        logging_config.setup_logging()

        logger.info("password=%s", secret)

        for handler in logger.handlers:
            handler.flush()

        console = capsys.readouterr().err

        log_file = (
            tmp_path
            / "development_manager/storage/logs/development_manager.log"
        )

        file_text = log_file.read_text(encoding="utf-8")

        assert secret not in console
        assert secret not in file_text
        assert "password=***" in console
        assert "password=***" in file_text

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


def test_setup_logging_protects_existing_handlers(
    tmp_path, monkeypatch
):
    logger = logging.Logger("development_manager")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)

    logger.addHandler(handler)

    monkeypatch.setattr(
        logging_config,
        "__file__",
        str(tmp_path / "development_manager/core/logging_config.py"),
    )

    monkeypatch.setattr(
        logging_config,
        "get_settings",
        lambda: SimpleNamespace(log_level="INFO"),
    )

    monkeypatch.setattr(
        logging_config,
        "logging",
        SimpleNamespace(
            getLogger=lambda name: logger,
            Formatter=logging.Formatter,
            StreamHandler=logging.StreamHandler,
        ),
    )

    try:
        logging_config.setup_logging()
        logging_config.setup_logging()

        logger.info("password=%s", "private-existing-secret")

        assert "private-existing-secret" not in stream.getvalue()
        assert "password=***" in stream.getvalue()

        filters = [
            f for f in handler.filters
            if isinstance(f, SecretMaskFilter)
        ]

        assert len(filters) == 1

    finally:
        logger.removeHandler(handler)
        handler.close()


async def test_application_initializes_protected_logging(monkeypatch):
    from development_manager.core import application

    calls = []

    def fake_setup_logging():
        calls.append("logging")

    async def fake_initialize_all(self):
        calls.append("registry")

    app = application.Application()

    monkeypatch.setattr(
        application,
        "setup_logging",
        fake_setup_logging,
        raising=False,
    )

    monkeypatch.setattr(
        type(app.registry),
        "initialize_all",
        fake_initialize_all,
    )

    await app.initialize()
    await app.initialize()

    assert calls == ["logging", "registry"]
    assert app.initialized is True


def test_jarvis_logger_masks_historical_logs(tmp_path):
    from jarvis.core.logger import JarvisLogger

    instance = JarvisLogger.__new__(JarvisLogger)
    instance.logger = logging.Logger("test-jarvis")
    instance.log_file = tmp_path / "jarvis.log"

    instance.log_file.write_text(
        "password=private-historical-secret\n"
        "JARVIS status: active\n",
        encoding="utf-8",
    )

    result = instance.get_logs()

    assert "private-historical-secret" not in result
    assert "password=***" in result
    assert "JARVIS status: active" in result


def test_jarvis_logger_missing_file(tmp_path):
    from jarvis.core.logger import JarvisLogger

    instance = JarvisLogger.__new__(JarvisLogger)
    instance.logger = logging.Logger("test-jarvis")
    instance.log_file = tmp_path / "missing.log"

    assert instance.get_logs() == "Журнал пока пуст."


def test_jarvis_logger_protects_existing_handlers(
    tmp_path, monkeypatch
):
    from jarvis.core import logger as logger_module

    logger = logging.Logger("test-jarvis")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)

    logger.addHandler(handler)

    monkeypatch.setattr(
        logger_module,
        "__file__",
        str(tmp_path / "jarvis/core/logger.py"),
    )

    monkeypatch.setattr(
        logger_module,
        "logging",
        SimpleNamespace(
            getLogger=lambda name: logger,
            INFO=logging.INFO,
            FileHandler=logging.FileHandler,
            Formatter=logging.Formatter,
        ),
    )

    try:
        instance = logger_module.JarvisLogger()
        logger_module.JarvisLogger()

        instance.info("password=private-jarvis-secret")

        assert "private-jarvis-secret" not in stream.getvalue()
        assert "password=***" in stream.getvalue()

        filters = [
            item for item in handler.filters
            if isinstance(item, SecretMaskFilter)
        ]

        assert len(filters) == 1

    finally:
        logger.removeHandler(handler)
        handler.close()
