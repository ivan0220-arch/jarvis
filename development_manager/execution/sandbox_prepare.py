SANDBOX_PREPARE_PROGRAM = r"""
import base64
import hashlib
import json
import re
import sys
import tempfile

from pathlib import Path


try:
    raw = sys.stdin.buffer.read(8 * 1024 * 1024 + 1)

    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Payload too large")

    payload = json.loads(raw)
    files = payload["files"]

    if not isinstance(files, list) or not 1 <= len(files) <= 1200:
        raise ValueError("Invalid file count")

    seen = set()
    errors = []
    total_bytes = 0

    with tempfile.TemporaryDirectory(
        prefix="jarvis-"
    ) as directory:

        root = Path(directory)

        for item in files:
            path = item["path"]

            if not isinstance(path, str) or len(path) > 240:
                raise ValueError("Invalid path")

            parts = path.split("/")

            if (
                len(parts) < 2
                or parts[0] not in {"development_manager", "jarvis"}
                or not parts[-1].endswith(".py")
                or any(
                    part in {"", ".", ".."}
                    or part.startswith(".")
                    or not re.fullmatch(r"[A-Za-z0-9_.-]+", part)
                    for part in parts
                )
            ):
                raise ValueError("Invalid path")

            normalized = path.casefold()

            if normalized in seen:
                raise ValueError("Duplicate path")

            seen.add(normalized)

            content = base64.b64decode(
                item["content"], validate=True
            )

            if len(content) > 512 * 1024:
                raise ValueError("File too large")

            total_bytes += len(content)

            if total_bytes > 5 * 1024 * 1024:
                raise ValueError("Source limit exceeded")

            if hashlib.sha256(content).hexdigest() != item["sha256"]:
                raise ValueError("Hash mismatch")

            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)

            with target.open("xb") as file:
                file.write(content)

            try:
                compile(content, path, "exec")

            except (SyntaxError, ValueError):
                errors.append(path)

        print(json.dumps({
            "status": "prepared",
            "files": len(seen),
            "syntax_errors": errors,
        }))

except (ValueError, TypeError, KeyError, OSError):
    print(json.dumps({"status": "error"}))
    raise SystemExit(2)
"""
