import hashlib
import json
import os
import platform
import sys

from importlib.metadata import version, PackageNotFoundError

import psutil


def environment_digest(label):
    if (
        type(label) is not str
        or not label.strip()
        or len(label) > 80
    ):
        raise ValueError("Invalid environment label")

    packages = {}

    for name in (
        "pytest",
        "pytest-asyncio",
        "anyio",
        "psutil",
    ):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None

    data = {
        "version": 1,
        "label": label,
        "system": platform.system(),
        "release": platform.release(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "implementation": sys.implementation.name,
        "cpu_count": os.cpu_count(),
        "memory_bytes": psutil.virtual_memory().total,
        "packages": packages,
    }

    return hashlib.sha256(json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()).hexdigest()
