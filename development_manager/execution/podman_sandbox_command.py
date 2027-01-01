import os
import re
import uuid

from pathlib import PureWindowsPath
from math import ceil

from development_manager.execution.sandbox_policy import SandboxPolicy


class PodmanSandboxCommand:
    IMAGE = (
        "sha256:979e616872f487315bfcbf0363702aec93e81d3caa74ffd134082fa0e0631c68"
    )

    def __init__(self, policy=None, image=None):
        self.policy = SandboxPolicy() if policy is None else policy

        if type(self.policy) is not SandboxPolicy:
            raise TypeError("Invalid sandbox policy")

        self.image = self.IMAGE if image is None else image

        if not isinstance(self.image, str) or not re.fullmatch(
            r"sha256:[a-f0-9]{64}", self.image
        ):
            raise ValueError("Pinned image ID required")

        wsl = PureWindowsPath(
            os.environ.get("SystemRoot", r"C:\Windows")
        ) / "System32" / "wsl.exe"

        self.prefix = (
            str(wsl),
            "-d", "Ubuntu-24.04",
            "-u", "ivan",
            "--exec", "/usr/bin/podman",
        )

    @staticmethod
    def new_name():
        return "jarvis-test-" + uuid.uuid4().hex

    @staticmethod
    def validate_name(name):
        if not isinstance(name, str) or not re.fullmatch(
            r"jarvis-test-[a-f0-9]{32}", name
        ):
            raise ValueError("Invalid container name")

    def run_command(self, name, program, timeout_seconds):
        self.validate_name(name)

        if not isinstance(program, str) or not program.strip():
            raise ValueError("Invalid Python program")

        if len(program.encode("utf-8")) > 8192:
            raise ValueError("Python program too large")

        timeout = ceil(self.policy.timeout(timeout_seconds))

        return (
            *self.prefix,
            "run",
            f"--name={name}",
            "--pull=never",
            f"--timeout={timeout}",
            "--http-proxy=false",
            "--log-driver=none",
            "--interactive",
            "--workdir=/tmp",
            "--env=HOME=/tmp",
            *self.policy.container_args(),
            self.image,
            "python", "-I", "-B", "-c", program,
        )

    def cleanup_command(self, name):
        self.validate_name(name)

        return (
            *self.prefix,
            "rm",
            "--force",
            "--ignore",
            "--time=0",
            name,
        )
