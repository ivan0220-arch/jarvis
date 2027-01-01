import pytest

from types import SimpleNamespace

from development_manager.core import platform_environment as module
from development_manager.core.platform_environment import (
    HostPlatform as OS,
    HostArchitecture as Arch,
    DeviceRole as Role,
    classify_platform,
    classify_architecture,
    classify_role,
    detect_host,
)


@pytest.mark.parametrize("value,android,expected", [
    ("win32", False, OS.WINDOWS),
    ("linux", False, OS.LINUX),
    ("darwin", False, OS.MACOS),
    ("ios", False, OS.IOS),
    ("android", False, OS.ANDROID),
    ("linux", True, OS.ANDROID),
    ("freebsd", False, OS.UNKNOWN),
    ("win32", True, OS.WINDOWS),
])
def test_platform(value, android, expected):
    assert classify_platform(
        value, android_runtime=android
    ) is expected


@pytest.mark.parametrize("value,expected", [
    ("AMD64", Arch.X86_64),
    ("x86_64", Arch.X86_64),
    ("arm64", Arch.ARM64),
    ("aarch64", Arch.ARM64),
    ("i686", Arch.X86),
    ("x86", Arch.X86),
    ("armv7l", Arch.ARM32),
    ("armv8l", Arch.ARM32),
    ("riscv64", Arch.UNKNOWN),
])
def test_architecture(value, expected):
    assert classify_architecture(value) is expected

@pytest.mark.parametrize("host,expected", [
    (OS.WINDOWS, Role.COMPUTE_NODE),
    (OS.LINUX, Role.COMPUTE_NODE),
    (OS.MACOS, Role.COMPUTE_NODE),
    (OS.IOS, Role.MOBILE_CLIENT),
    (OS.ANDROID, Role.MOBILE_CLIENT),
    (OS.UNKNOWN, Role.UNSUPPORTED),
])
def test_role(host, expected):
    assert classify_role(host) is expected


@pytest.mark.parametrize("system,machine,android,expected,role", [
    ("win32", "AMD64", False, OS.WINDOWS, Role.COMPUTE_NODE),
    ("linux", "x86_64", False, OS.LINUX, Role.COMPUTE_NODE),
    ("darwin", "arm64", False, OS.MACOS, Role.COMPUTE_NODE),
    ("ios", "arm64", False, OS.IOS, Role.MOBILE_CLIENT),
    ("linux", "aarch64", True, OS.ANDROID, Role.MOBILE_CLIENT),
])
def test_detect(monkeypatch, system, machine, android, expected, role):
    fake_sys = SimpleNamespace(platform=system)

    if android:
        fake_sys.getandroidapilevel = lambda: 34

    monkeypatch.setattr(module, "sys", fake_sys)
    monkeypatch.setattr(
        module, "platform",
        SimpleNamespace(machine=lambda: machine),
    )

    result = detect_host()

    assert result.platform is expected
    assert result.role is role
    assert result.architecture is classify_architecture(machine)


def test_invalid_platform():
    with pytest.raises(TypeError):
        classify_platform(None)


def test_invalid_architecture():
    with pytest.raises(TypeError):
        classify_architecture(123)


def test_invalid_role():
    with pytest.raises(TypeError):
        classify_role("windows")
