from dataclasses import dataclass
from math import isfinite
from typing import ClassVar


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    CONTAINER_UID: ClassVar[int] = 10001
    CONTAINER_GID: ClassVar[int] = 10001

    cpus: int = 2
    memory_mb: int = 3072
    pids: int = 128

    def __post_init__(self):
        for name, low, high in (
            ("cpus", 1, 2),
            ("memory_mb", 256, 3072),
            ("pids", 16, 128),
        ):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(name)

    def timeout(self, seconds):
        if (
            type(seconds) not in (int, float)
            or not 0.01 <= seconds <= 900
            or not isfinite(seconds)
        ):
            raise ValueError("Invalid timeout")

        return min(float(seconds), 600.0)

    def container_args(self):
        return (
            "--rm",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            f"--user={self.CONTAINER_UID}:{self.CONTAINER_GID}",
            f"--cpus={self.cpus}",
            f"--memory={self.memory_mb}m",
            f"--memory-swap={self.memory_mb}m",
            f"--pids-limit={self.pids}",
            "--tmpfs=/tmp:rw,nosuid,nodev,size=128m",
        )
