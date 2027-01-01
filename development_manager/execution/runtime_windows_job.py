import asyncio
import math
import ctypes
import os
import re
import secrets

from ctypes import wintypes


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IOCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IOCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _BasicAccounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


def _api():
    if os.name != "nt":
        raise RuntimeError("Windows Job Objects unavailable")

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    signatures = {
        "CreateJobObjectW": (
            [ctypes.c_void_p, wintypes.LPCWSTR],
            wintypes.HANDLE,
        ),
        "SetInformationJobObject": (
            [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            ],
            wintypes.BOOL,
        ),
        "OpenJobObjectW": (
            [
                wintypes.DWORD,
                wintypes.BOOL,
                wintypes.LPCWSTR,
            ],
            wintypes.HANDLE,
        ),
        "QueryInformationJobObject": (
            [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD),
            ],
            wintypes.BOOL,
        ),
        "TerminateJobObject": (
            [wintypes.HANDLE, wintypes.UINT],
            wintypes.BOOL,
        ),
        "AssignProcessToJobObject": (
            [wintypes.HANDLE, wintypes.HANDLE],
            wintypes.BOOL,
        ),
        "GetCurrentProcess": ([], wintypes.HANDLE),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
    }

    for name, (arguments, result) in signatures.items():
        function = getattr(kernel, name)
        function.argtypes = arguments
        function.restype = result

    return kernel

class WindowsRuntimeJob:
    def __init__(self, *, attempt_id=None):
        if attempt_id is not None and (
            not isinstance(attempt_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", attempt_id)
        ):
            raise ValueError("Invalid attempt identity")

        self._kernel = _api()

        if attempt_id is None:
            self._name = "Local\\JARVIS-" + secrets.token_hex(16)
        else:
            self._name = "Global\\JARVIS-" + attempt_id

        ctypes.set_last_error(0)

        handle = self._kernel.CreateJobObjectW(
            None, self._name
        )

        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())

        if ctypes.get_last_error() == 183:
            self._kernel.CloseHandle(handle)
            raise RuntimeError("Runtime job already exists")

        self._handle = handle

        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000

        if not self._kernel.SetInformationJobObject(
            handle, 9,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            error = ctypes.get_last_error()
            self.close()
            raise ctypes.WinError(error)

    @classmethod
    def open_existing(cls, attempt_id):
        if (
            not isinstance(attempt_id, str)
            or not re.fullmatch(r"[a-f0-9]{32}", attempt_id)
        ):
            raise ValueError("Invalid attempt identity")

        instance = cls.__new__(cls)

        instance._kernel = _api()
        instance._name = "Global\\JARVIS-" + attempt_id

        handle = instance._kernel.OpenJobObjectW(
            0x0004 | 0x0008,
            False,
            instance._name,
        )

        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())

        instance._handle = handle

        return instance

    @property
    def name(self):
        return self._name

    @property
    def closed(self):
        return self._handle is None

    @property
    def active_processes(self):
        if self.closed:
            raise RuntimeError("Runtime job is closed")

        info = _BasicAccounting()

        if not self._kernel.QueryInformationJobObject(
            self._handle,
            1,
            ctypes.byref(info),
            ctypes.sizeof(info),
            None,
        ):
            raise ctypes.WinError(ctypes.get_last_error())

        return int(info.ActiveProcesses)

    async def terminate_and_wait(self, *, timeout=10.0):
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or not 0.01 <= timeout <= 60
        ):
            raise ValueError("Invalid termination timeout")

        if self.active_processes == 0:
            return

        if not self._kernel.TerminateJobObject(
            self._handle, 1
        ):
            raise ctypes.WinError(ctypes.get_last_error())

        async with asyncio.timeout(timeout):
            while self.active_processes != 0:
                await asyncio.sleep(0.05)

    def close(self):
        if self._handle is None:
            return

        if not self._kernel.CloseHandle(self._handle):
            raise ctypes.WinError(ctypes.get_last_error())

        self._handle = None

    def __enter__(self):
        if self.closed:
            raise RuntimeError("Runtime job is closed")

        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def attach_current_process(name):
    if not isinstance(name, str) or not re.fullmatch(
        r"(?:Local|Global)\\JARVIS-[a-f0-9]{32}", name
    ):
        raise ValueError("Invalid runtime job name")

    kernel = _api()

    handle = kernel.OpenJobObjectW(0x0001, False, name)

    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        if not kernel.AssignProcessToJobObject(
            handle, kernel.GetCurrentProcess()
        ):
            raise ctypes.WinError(ctypes.get_last_error())

    finally:
        if not kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())


WINDOWS_JOB_BOOTSTRAP = r"""
import runpy
import subprocess
import sys

module = runpy.run_path(sys.argv[1])
module["attach_current_process"](sys.argv[2])

sys.stdout.buffer.write(b"JARVIS_JOB_READY\n")
sys.stdout.buffer.flush()

raise SystemExit(subprocess.call(
    [sys.executable, "-I", "-B", *sys.argv[3:]],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
))
"""


_GO_MARKER = "raise SystemExit(subprocess.call("

if WINDOWS_JOB_BOOTSTRAP.count(_GO_MARKER) != 1:
    raise RuntimeError("Guardian bootstrap mismatch")

GUARDED_WINDOWS_JOB_BOOTSTRAP = WINDOWS_JOB_BOOTSTRAP.replace(
    _GO_MARKER,
    r"""
import os

command = b"".join(
    os.read(sys.stdin.fileno(), 1)
    for _ in range(3)
)

if command != b"GO\n":
    raise SystemExit(24)

""" + _GO_MARKER,
    1,
)
