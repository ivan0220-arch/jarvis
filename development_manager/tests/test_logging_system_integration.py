import logging
from logging.handlers import RotatingFileHandler
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient

from jarvis.core import logger as logger_module
from jarvis.gateway.api import server


def test_complete_logging_system(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv(
        "JARVIS_PASSWORD",
        "logging-integration-password",
    )

    monkeypatch.setattr(
        logger_module,
        "__file__",
        str(tmp_path / "jarvis/core/logger.py"),
    )

    monkeypatch.setattr(
        logger_module,
        "get_settings",
        lambda: SimpleNamespace(log_level="INFO"),
    )

    root_logger = logging.getLogger("jarvis")

    previous_handlers = tuple(root_logger.handlers)
    previous_level = root_logger.level
    previous_propagate = root_logger.propagate

    for handler in previous_handlers:
        root_logger.removeHandler(handler)

    secrets = (
        "private-rotation-password-123",
        "private-current-token-456",
        "private-exception-secret-789",
        "private-api-internal-error-012",
    )

    try:
        with TestClient(server.app, base_url="https://testserver") as client:
            # Authorization protects log access
            assert client.get("/api/logs").status_code == 401

            login = client.post(
                "/api/auth/login",
                json={
                    "password": "logging-integration-password",
                },
            )

            assert login.status_code == 200
            assert client.get("/api/logs").status_code == 200

            # Centralized logging
            instance = logger_module.JarvisLogger()
            second = logger_module.JarvisLogger()

            assert instance.logger is second.logger
            assert instance.logger is root_logger
            assert len(root_logger.handlers) == 1

            handler = root_logger.handlers[0]

            assert isinstance(handler, RotatingFileHandler)
            assert root_logger.propagate is False

            # Write and rotate
            instance.info("ARCHIVE-INTEGRATION-RECORD")
            instance.info(f"password={secrets[0]}")

            handler.doRollover()

            # Component identity and logging levels
            component_logger = logging.getLogger(
                "jarvis.integration"
            )

            component_logger.debug("HIDDEN-DEBUG-RECORD")
            component_logger.info("CURRENT-INTEGRATION-RECORD")
            component_logger.warning(
                "access_token=%s",
                secrets[1],
            )

            # Safe exception traceback
            try:
                raise RuntimeError(
                    f"client_secret={secrets[2]}"
                )
            except RuntimeError:
                component_logger.exception(
                    "INTEGRATION-EXCEPTION"
                )

            # Real API error handling
            monkeypatch.setattr(
                server.kb,
                "list_recent",
                Mock(side_effect=RuntimeError(secrets[3])),
            )

            failed = client.get("/api/tasks")

            assert failed.status_code == 500
            assert failed.json() == {
                "detail": "Internal server error"
            }

            # Files and archive
            active_path = instance.log_file
            archive_path = active_path.with_suffix(".log.1")

            assert active_path.is_file()
            assert archive_path.is_file()

            active = active_path.read_text(encoding="utf-8")
            archive = archive_path.read_text(encoding="utf-8")

            for secret in secrets:
                assert secret not in active
                assert secret not in archive
                assert secret not in failed.text

            assert "ARCHIVE-INTEGRATION-RECORD" in archive
            assert "ARCHIVE-INTEGRATION-RECORD" not in active

            assert active.count(
                "CURRENT-INTEGRATION-RECORD"
            ) == 1

            assert "jarvis.integration" in active
            assert "HIDDEN-DEBUG-RECORD" not in active
            assert "INTEGRATION-EXCEPTION" in active
            assert "RuntimeError" in active
            assert "Unhandled API exception" in active

            # API and local reader use the same mechanism
            response = client.get("/api/logs?lines=200")

            assert response.status_code == 200

            payload = response.json()
            text = "\n".join(payload["logs"])

            assert payload["count"] == len(payload["logs"])

            assert "CURRENT-INTEGRATION-RECORD" in text
            assert "ARCHIVE-INTEGRATION-RECORD" not in text
            assert "Unhandled API exception" in text

            assert instance.get_logs(lines=200) == text

            limited = client.get("/api/logs?lines=1")

            assert limited.status_code == 200
            assert limited.json()["count"] == 1

            for secret in secrets:
                assert secret not in text

            # Session cleanup
            assert client.post("/api/auth/logout").status_code == 200
            assert client.get("/api/logs").status_code == 401

        assert server.app.state.api_ready is False

    finally:
        for handler in list(root_logger.handlers):
            root_logger.removeHandler(handler)
            handler.close()

        for handler in previous_handlers:
            root_logger.addHandler(handler)

        root_logger.setLevel(previous_level)
        root_logger.propagate = previous_propagate
