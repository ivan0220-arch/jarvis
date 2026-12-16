from __future__ import annotations

import logging
import re


_PATTERNS: list[tuple[re.Pattern, str]] = [
    # DeepSeek / OpenAI keys: sk-xxxxx
    (re.compile(r"\bsk-[A-Za-z0-9_-]{10,}\b"), "sk-***"),

    # JARVIS API keys: jvs_xxxxx
    (re.compile(r"\bjvs_[A-Za-z0-9_-]{10,}\b"), "jvs_***"),

    # Telegram bot token: 1234567890:AAHxxxxxxxxxxxxxxxxxxxxxxxxxxx
    (re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b"), "***:***"),

    # Bearer tokens in headers
    (re.compile(r"\bBearer\s+[A-Za-z0-9_.-]{10,}"), "Bearer ***"),

    # ENV-style secrets: KEY=value (skip already-masked ***)
    (
        re.compile(
            r"\b(JARVIS_PASSWORD|JARVIS_SECRET_KEY|DEEPSEEK_API_KEY|"
            r"TELEGRAM_BOT_TOKEN|OPENAI_API_KEY)\s*=\s*(?!\*\*\*)\S+"
        ),
        r"\1=***",
    ),

    # password=... or password: ...
    (
        re.compile(
            r'\b(password|passwd|pwd)\s*[:=]\s*(?!\*\*\*)["\']?[^\s"\']+["\']?',
            re.IGNORECASE,
        ),
        r"\1=***",
    ),
]


def mask_secrets(text: str) -> str:
    """Заменяет секреты в тексте на ***."""
    if not text:
        return text
    result = text
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    return result


class SecretMaskFilter(logging.Filter):
    """Logging filter: маскирует секреты в msg и args."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, str):
                record.msg = mask_secrets(record.msg)

            if record.args:
                if isinstance(record.args, tuple):
                    record.args = tuple(
                        mask_secrets(a) if isinstance(a, str) else a
                        for a in record.args
                    )
                elif isinstance(record.args, dict):
                    record.args = {
                        k: mask_secrets(v) if isinstance(v, str) else v
                        for k, v in record.args.items()
                    }
        except Exception:
            pass
        return True