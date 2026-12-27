from __future__ import annotations

import logging
import re


_SENSITIVE_FIELDS = {
    "password",
    "passwd",
    "pwd",
    "jarvis_password",
    "jarvis_secret_key",
    "api_key",
    "x_api_key",
    "raw_key",
    "key_hash",
    "deepseek_api_key",
    "openai_api_key",
    "telegram_bot_token",
    "authorization",
    "proxy_authorization",
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "client_secret",
    "secret",
    "secret_key",
    "private_key",
    "cookie",
    "set_cookie",
    "session_id",
    "jarvis_session",
}


_MASKED_VALUES = {
    "***",
    "sk-***",
    "jvs_***",
    "***:***",
}


_HEADER_FIELDS = {
    "authorization",
    "proxy_authorization",
    "cookie",
    "set_cookie",
}


def _field_names(fields):
    return "|".join(
        r"[-_ ]?".join(
            re.escape(part)
            for part in name.split("_")
        )
        for name in sorted(
            fields,
            key=lambda name: (-len(name), name),
        )
    )


_FIELD_PATTERN = re.compile(
    r"""(?<![\w-])(?P<key>["']?(?:"""
    + _field_names(_SENSITIVE_FIELDS - _HEADER_FIELDS)
    + r""")["']?)(?![\w-])"""
    + r"""(?P<separator>[ \t]*[:=][ \t]*)"""
    + r"""(?P<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;}\]]+)""",
    re.IGNORECASE,
)


_HEADER_PATTERN = re.compile(
    r"""(?<![\w-])(?P<key>["']?(?:"""
    + _field_names(_HEADER_FIELDS)
    + r""")["']?)(?![\w-])"""
    + r"""(?P<separator>[ \t]*[:=][ \t]*)"""
    + r"""(?P<value>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\r\n]+)""",
    re.IGNORECASE,
)


_PEM_PATTERN = re.compile(
    r"-----BEGIN (?P<kind>(?:[A-Z0-9]+ )*PRIVATE KEY)-----"
    r"[\s\S]*?"
    r"-----END (?P=kind)-----",
    re.IGNORECASE,
)


_PATTERNS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(r"\bsk-[A-Za-z0-9_-]{10,}"),
        "sk-***",
    ),
    (
        re.compile(r"\bjvs_[A-Za-z0-9_-]{10,}"),
        "jvs_***",
    ),
    (
        re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}"),
        "***:***",
    ),
    (
        re.compile(
            r"\b(Bearer)\s+"
            r"(?!(?:sk-\*\*\*|jvs_\*\*\*|\*\*\*))"
            r"[A-Za-z0-9_.~+/-]+=*",
            re.IGNORECASE,
        ),
        r"\1 ***",
    ),
]


def _mask_field(match: re.Match) -> str:
    value = match.group("value")
    quote = ""

    if len(value) >= 2 and value[0] in ("'", '"'):
        if value[-1] == value[0]:
            quote = value[0]
            value = value[1:-1]

    if value in _MASKED_VALUES:
        return match.group(0)

    return (
        match.group("key")
        + match.group("separator")
        + quote
        + "***"
        + quote
    )


def _mask_header(match: re.Match) -> str:
    value = match.group("value")

    if len(value) >= 2 and value[0] in ("'", '"'):
        if value[-1] == value[0]:
            value = value[1:-1]

    if re.fullmatch(
        r"Bearer[ \t]+(?:sk-\*\*\*|jvs_\*\*\*|\*\*\*)",
        value,
        re.IGNORECASE,
    ):
        return match.group(0)

    return _mask_field(match)


def mask_secrets(text: str | None) -> str | None:
    if not text:
        return text

    result = _PEM_PATTERN.sub(
        lambda match: (
            f"-----BEGIN {match.group('kind')}-----\n"
            "***\n"
            f"-----END {match.group('kind')}-----"
        ),
        text,
    )

    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)

    result = _HEADER_PATTERN.sub(_mask_header, result)

    return _FIELD_PATTERN.sub(_mask_field, result)


def mask_sensitive_data(value):
    """Return a sanitized copy of structured data."""

    if isinstance(value, dict):
        result = {}

        for key, item in value.items():
            normalized = re.sub(
                r"(?<=[a-z0-9])(?=[A-Z])",
                "_",
                str(key),
            )

            normalized = re.sub(
                r"[-\s]+", "_", normalized
            ).strip().casefold()

            safe_key = mask_secrets(key) if isinstance(key, str) else key

            if normalized in _SENSITIVE_FIELDS:
                result[safe_key] = "***"
            else:
                result[safe_key] = mask_sensitive_data(item)

        return result

    if isinstance(value, list):
        return [
            mask_sensitive_data(item)
            for item in value
        ]

    if isinstance(value, tuple):
        return tuple(
            mask_sensitive_data(item)
            for item in value
        )

    if isinstance(value, str):
        return mask_secrets(value)

    return value


class SecretMaskFilter(logging.Filter):
    """Mask secrets after logging message formatting."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            if isinstance(record.msg, (dict, list, tuple)):
                record.msg = mask_sensitive_data(record.msg)

            if isinstance(record.args, (dict, list, tuple)):
                record.args = mask_sensitive_data(record.args)

            message = record.getMessage()

            exception_text = record.exc_text

            if record.exc_info and not exception_text:
                exception_text = logging.Formatter().formatException(
                    record.exc_info
                )

            record.msg = mask_secrets(message)
            record.args = ()
            record.message = record.msg

            record.exc_text = mask_secrets(exception_text)
            record.exc_info = None

            record.stack_info = mask_secrets(record.stack_info)

        except Exception:
            record.msg = "[Log message omitted: masking failed]"
            record.message = record.msg
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None

        return True
