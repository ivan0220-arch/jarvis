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