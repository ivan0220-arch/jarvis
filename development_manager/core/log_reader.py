from __future__ import annotations

import re
from pathlib import Path

from development_manager.core.secret_masker import mask_secrets


DEFAULT_LINES = 200
MAX_LINES = 1000
MAX_READ_BYTES = 1024 * 1024
BLOCK_SIZE = 8192


_PEM_MARKER = re.compile(
    r"-----(BEGIN|END) "
    r"(?:[A-Z0-9]+ )*PRIVATE KEY-----",
    re.IGNORECASE,
)


def _mask_pem_fragments(text: str) -> str:
    """Conservatively remove complete or partial PEM records."""

    parts = []
    cursor = 0
    opening = None

    for marker in _PEM_MARKER.finditer(text):
        if marker.group(1).upper() == "BEGIN":
            if opening is None:
                opening = marker.start()

        elif opening is None:
            # Tail may begin inside an old private key.
            parts = ["***"]
            cursor = marker.end()

        else:
            parts.append(text[cursor:opening])
            parts.append("***")
            cursor = marker.end()
            opening = None

    if opening is not None:
        parts.append(text[cursor:opening])
        parts.append("***")
    else:
        parts.append(text[cursor:])

    return "".join(parts)


def read_log_tail(
    path: Path,
    lines: int = DEFAULT_LINES,
    *,
    max_bytes: int = MAX_READ_BYTES,
    block_size: int = BLOCK_SIZE,
) -> list[str]:

    if type(lines) is not int:
        raise ValueError("lines must be an integer")

    if type(max_bytes) is not int or max_bytes < 1:
        raise ValueError("max_bytes must be positive")

    if type(block_size) is not int or block_size < 1:
        raise ValueError("block_size must be positive")

    lines = max(1, min(lines, MAX_LINES))

    chunks = []
    bytes_read = 0
    newline_count = 0

    with path.open("rb") as stream:
        stream.seek(0, 2)
        position = stream.tell()

        while (
            position > 0
            and bytes_read < max_bytes
            and newline_count <= lines
        ):
            size = min(
                block_size,
                position,
                max_bytes - bytes_read,
            )

            position -= size

            stream.seek(position)
            chunk = stream.read(size)

            chunks.append(chunk)
            bytes_read += len(chunk)
            newline_count += chunk.count(b"\n")

            if not chunk:
                break

    raw = b"".join(reversed(chunks))

    if not raw:
        return []

    if position > 0:
        # Never return a partial first line or UTF-8 character.
        first_newline = raw.find(b"\n")

        if first_newline == -1:
            return [
                "[Log record omitted: exceeds read limit]"
            ]

        raw = raw[first_newline + 1:]

    text = raw.decode("utf-8", errors="replace")

    text = _mask_pem_fragments(text)
    text = mask_secrets(text)

    return text.splitlines()[-lines:]
