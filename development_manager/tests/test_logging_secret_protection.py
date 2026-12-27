import logging

import pytest

from development_manager.core.logging_config import configure_logger
from development_manager.core.secret_masker import mask_secrets


SECRET = "private-test-value-87654321"


@pytest.mark.parametrize(
    "template",
    [
        "access_token={secret}",
        "refresh_token={secret}",
        "refreshToken={secret}",
        "client_secret={secret}",
        "api_key={secret}",
        "session_id={secret}",
        "private_key={secret}",
        'payload={{"token": "{secret}"}}',
        "Authorization: Basic {secret}",
        "Cookie: session={secret}; theme=dark",
        "Set-Cookie: session={secret}; HttpOnly",
        "-----BEGIN PRIVATE KEY-----\n{secret}\n-----END PRIVATE KEY-----",
    ],
)
def test_extended_secret_masking(template):
    message = template.format(secret=SECRET)

    result = mask_secrets(message)

    assert SECRET not in result
    assert "***" in result
    assert mask_secrets(result) == result


def test_normal_log_fields_are_preserved():
    text = (
        "token_usage=150 "
        "task_count=42 "
        "status=running "
        "password_length=12"
    )

    assert mask_secrets(text) == text


def test_rotated_logs_do_not_contain_secrets(tmp_path):
    logger = logging.Logger("secure-rotation")
    log_file = tmp_path / "secure.log"

    secrets = (
        "private-archive-token-123",
        "private-archive-client-secret-456",
        "private-active-session-789",
    )

    try:
        configure_logger(
            logger,
            log_file,
            max_bytes=4096,
            backup_count=3,
        )

        handler = logger.handlers[0]

        logger.info(
            "FIRST-RECORD access_token=%s",
            secrets[0],
        )

        handler.doRollover()

        try:
            raise RuntimeError(
                f"client_secret={secrets[1]}"
            )
        except RuntimeError:
            logger.exception("SECOND-RECORD")

        handler.doRollover()

        logger.info(
            "THIRD-RECORD session_id=%s",
            secrets[2],
        )

        files = list(tmp_path.glob("secure.log*"))

        assert len(files) == 3

        content = "\n".join(
            file.read_text(encoding="utf-8")
            for file in files
        )

        for secret in secrets:
            assert secret not in content

        assert "FIRST-RECORD" in content
        assert "SECOND-RECORD" in content
        assert "THIRD-RECORD" in content
        assert "RuntimeError" in content

    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()
