import logging

from development_manager.core.secret_masker import (
    SecretMaskFilter,
    mask_secrets,
)


def test_mask_deepseek_key():
    text = "Authorization: Bearer sk-abc123def456ghi789jkl012"
    result = mask_secrets(text)
    assert "sk-abc123" not in result
    assert "sk-***" in result


def test_mask_jarvis_api_key():
    text = "Header X-API-Key: jvs_aBcDeFgHiJkLmNoPqRsTuVwXyZ1234567890"
    result = mask_secrets(text)
    assert "jvs_aBcDeFgHiJkLmNoPqRsTuVwXyZ1234567890" not in result
    assert "jvs_***" in result


def test_mask_telegram_token():
    text = "TELEGRAM_BOT_TOKEN=1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
    result = mask_secrets(text)
    assert "1234567890:AAH" not in result
    assert "***:***" in result


def test_mask_env_style():
    text = "JARVIS_PASSWORD=secretpass123"
    result = mask_secrets(text)
    assert "secretpass123" not in result
    assert "JARVIS_PASSWORD=***" in result


def test_mask_password_kv():
    text = 'user says: password=MySecretPwd'
    result = mask_secrets(text)
    assert "MySecretPwd" not in result
    assert "password=***" in result


def test_normal_text_unchanged():
    text = "JARVIS status: active. CPU 24%, RAM 56%."
    assert mask_secrets(text) == text


def test_empty_text():
    assert mask_secrets("") == ""
    assert mask_secrets(None) is None


def test_logging_filter_masks_record():
    """SecretMaskFilter маскирует record.msg в logging."""
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Capture()
    handler.addFilter(SecretMaskFilter())

    log = logging.getLogger("test_secret_masker")
    log.setLevel(logging.INFO)
    log.addHandler(handler)

    try:
        log.info("Authorization: Bearer sk-abc123def456ghi789jkl012")
        assert len(records) == 1
        assert "sk-abc123" not in records[0]
        assert "sk-***" in records[0]
    finally:
        log.removeHandler(handler)

def test_mask_lowercase_bearer():
    secret = "private-token-1234567890"

    result = mask_secrets(f"authorization: bearer {secret}")

    assert secret not in result


def test_mask_generic_api_key_header():
    secret = "custom-api-secret-1234567890"

    result = mask_secrets(f"X-API-Key: {secret}")

    assert secret not in result


def test_mask_json_password_with_spaces():
    secret = "my private password"

    result = mask_secrets(
        '{"password": "' + secret + '"}'
    )

    assert secret not in result
    assert "private password" not in result
    assert "***" in result


def test_logging_filter_masks_formatted_password():
    secret = "private-password-123"

    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "password=%s",
        (secret,),
        None,
    )

    assert SecretMaskFilter().filter(record) is True

    result = record.getMessage()

    assert secret not in result
    assert "***" in result


def test_logging_filter_masks_structured_password():
    secret = "private password in dictionary"

    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "payload=%s",
        ({"password": secret},),
        None,
    )

    assert SecretMaskFilter().filter(record) is True

    result = record.getMessage()

    assert secret not in result
    assert "***" in result


def test_filter_masks_exception_traceback():
    import sys

    secret = "private-exception-secret-123"

    try:
        raise RuntimeError(f"X-API-Key: {secret}")
    except RuntimeError:
        record = logging.LogRecord(
            "test",
            logging.ERROR,
            __file__,
            1,
            "Operation failed",
            (),
            sys.exc_info(),
        )

    SecretMaskFilter().filter(record)

    result = logging.Formatter().format(record)

    assert secret not in result
    assert "RuntimeError" in result
    assert "***" in result


def test_filter_masks_cached_exception():
    secret = "private-cached-secret-123"

    record = logging.LogRecord(
        "test", logging.ERROR, __file__, 1, "Error", (), None
    )

    record.exc_text = f"RuntimeError: password={secret}"

    SecretMaskFilter().filter(record)

    result = logging.Formatter().format(record)

    assert secret not in result
    assert "***" in result


def test_filter_masks_stack_info():
    secret = "private-stack-secret-123"

    record = logging.LogRecord(
        "test", logging.ERROR, __file__, 1, "Error", (), None
    )

    record.stack_info = f"Stack info: password={secret}"

    SecretMaskFilter().filter(record)

    assert secret not in logging.Formatter().format(record)


def test_filter_failure_does_not_leak_metadata(monkeypatch):
    from development_manager.core import secret_masker

    secret = "private-masking-failure-123"

    def broken_mask(_):
        raise RuntimeError("Masking failed")

    monkeypatch.setattr(secret_masker, "mask_secrets", broken_mask)

    record = logging.LogRecord(
        "test",
        logging.ERROR,
        __file__,
        1,
        f"password={secret}",
        (),
        None,
    )

    record.exc_text = f"password={secret}"
    record.stack_info = f"password={secret}"

    SecretMaskFilter().filter(record)

    assert secret not in logging.Formatter().format(record)
