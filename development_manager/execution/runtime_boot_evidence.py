import ctypes
import hashlib
import os
import re

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class BootEvidence:
    machine_id: str
    uptime_ms: int

    def __post_init__(self):
        if (
            not isinstance(self.machine_id, str)
            or not re.fullmatch(r"[a-f0-9]{64}", self.machine_id)
        ):
            raise ValueError("Invalid machine identity")

        if (
            type(self.uptime_ms) is not int
            or not 0 <= self.uptime_ms < 2**63
        ):
            raise ValueError("Invalid system uptime")


def read_windows_boot_evidence():
    if os.name != "nt":
        raise RuntimeError("Windows boot evidence unavailable")

    import winreg

    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\Cryptography",
        0,
        winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
    ) as key:
        value, _ = winreg.QueryValueEx(key, "MachineGuid")

    machine = hashlib.sha256(
        str(UUID(value)).encode("ascii")
    ).hexdigest()

    kernel = ctypes.WinDLL("kernel32")

    uptime = kernel.GetTickCount64
    uptime.argtypes = []
    uptime.restype = ctypes.c_ulonglong

    return BootEvidence(machine, int(uptime()))


def reboot_confirmed(previous, current):
    if (
        type(previous) is not BootEvidence
        or type(current) is not BootEvidence
    ):
        raise TypeError("Invalid boot evidence")

    return (
        previous.machine_id == current.machine_id
        and current.uptime_ms + 2000 <= previous.uptime_ms
    )
