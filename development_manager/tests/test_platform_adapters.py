import pytest

from development_manager.core.platform_environment import (
    HostPlatform,
    HostArchitecture,
    HostEnvironment,
    classify_role,
    detect_host,
)

from development_manager.core.platform_adapter import (
    PlatformAdapter,
    PlatformAdapterError,
)

from development_manager.core.platform_adapter_factory import (
    create_platform_adapter,
    collect_local_capabilities,
)

from development_manager.core.device_capabilities import (
    DeviceCapabilities,
    DeviceFeature,
)


SUPPORTED = (
    HostPlatform.WINDOWS,
    HostPlatform.LINUX,
    HostPlatform.MACOS,
    HostPlatform.IOS,
    HostPlatform.ANDROID,
)


def make_environment(host):
    return HostEnvironment(
        platform=host,
        architecture=HostArchitecture.ARM64,
        role=classify_role(host),
    )


@pytest.mark.parametrize("host", SUPPORTED)
def test_adapter_factory(host):
    adapter = create_platform_adapter(host)

    assert isinstance(adapter, PlatformAdapter)
    assert adapter.platform is host


def test_unknown_platform_rejected():
    with pytest.raises(PlatformAdapterError):
        create_platform_adapter(HostPlatform.UNKNOWN)


@pytest.mark.parametrize("host", [
    "windows", None, 123, True,
])
def test_invalid_platform_rejected(host):
    with pytest.raises(TypeError):
        create_platform_adapter(host)


def test_local_capabilities():
    result = collect_local_capabilities()

    assert isinstance(result, DeviceCapabilities)
    assert result.environment == detect_host()


@pytest.mark.parametrize("host", SUPPORTED)
def test_platform_mismatch(host):
    adapter = create_platform_adapter(host)

    other = (
        HostPlatform.LINUX
        if host is HostPlatform.WINDOWS
        else HostPlatform.WINDOWS
    )

    with pytest.raises(PlatformAdapterError):
        adapter.inspect(make_environment(other))


@pytest.mark.parametrize("host", SUPPORTED)
def test_invalid_environment(host):
    adapter = create_platform_adapter(host)

    with pytest.raises(TypeError):
        adapter.inspect(None)


@pytest.mark.parametrize("host, module", [
    (HostPlatform.IOS, "ios_platform_adapter"),
    (HostPlatform.ANDROID, "android_platform_adapter"),
])
def test_mobile_capabilities(host, module, monkeypatch):
    import importlib

    environment = make_environment(host)

    target = importlib.import_module(
        f"development_manager.core.{module}"
    )

    monkeypatch.setattr(
        target, "detect_host", lambda: environment
    )

    result = create_platform_adapter(host).inspect(environment)

    assert result.environment == environment
    assert result.logical_cpus is None
    assert result.memory_bytes is None
    assert result.accelerators == ()
    assert result.features == ()
    assert not result.supports(
        DeviceFeature.PYTHON_EXECUTION
    )


class FakeAdapter(PlatformAdapter):

    def __init__(self, result):
        self.result = result

    @property
    def platform(self):
        return HostPlatform.WINDOWS

    def collect_capabilities(self, environment):
        return self.result


@pytest.mark.parametrize("result", [
    None, {}, [], "invalid", 123, True,
])
def test_invalid_adapter_result(result):
    adapter = FakeAdapter(result)

    with pytest.raises(PlatformAdapterError):
        adapter.inspect(
            make_environment(HostPlatform.WINDOWS)
        )


def test_adapter_environment_mismatch():
    result = DeviceCapabilities(
        environment=make_environment(HostPlatform.LINUX)
    )

    adapter = FakeAdapter(result)

    with pytest.raises(PlatformAdapterError):
        adapter.inspect(
            make_environment(HostPlatform.WINDOWS)
        )


def test_valid_adapter_result():
    environment = make_environment(HostPlatform.WINDOWS)

    result = DeviceCapabilities(
        environment=environment,
        logical_cpus=16,
        memory_bytes=128 * 1024**3,
    )

    assert FakeAdapter(result).inspect(environment) == result


def test_macos_capabilities(monkeypatch):
    from development_manager.core import macos_platform_adapter as module

    environment = make_environment(HostPlatform.MACOS)

    monkeypatch.setattr(
        module, "detect_host", lambda: environment
    )

    monkeypatch.setattr(
        module.os, "cpu_count", lambda: 16
    )

    values = {
        "SC_PHYS_PAGES": 4194304,
        "SC_PAGE_SIZE": 16384,
    }

    monkeypatch.setattr(
        module.os,
        "sysconf",
        lambda key: values[key],
        raising=False,
    )

    result = module.MacOSPlatformAdapter().inspect(environment)

    assert result.logical_cpus == 16
    assert result.memory_bytes == 64 * 1024**3
    assert result.environment == environment
    assert result.supports(DeviceFeature.PYTHON_EXECUTION)
    assert result.accelerators == ()


class FailingAdapter(FakeAdapter):

    def collect_capabilities(self, environment):
        raise self.result


@pytest.mark.parametrize("error", [
    OSError("Hardware unavailable"),
    PermissionError("Access denied"),
    RuntimeError("Probe failed"),
    ValueError("Invalid hardware data"),
    ImportError("Dependency unavailable"),
])
def test_adapter_collection_failure(error):
    adapter = FailingAdapter(error)

    with pytest.raises(PlatformAdapterError) as result:
        adapter.inspect(
            make_environment(HostPlatform.WINDOWS)
        )

    assert result.value.__cause__ is error


def test_adapter_error_preserved():
    error = PlatformAdapterError("Local environment mismatch")
    adapter = FailingAdapter(error)

    with pytest.raises(PlatformAdapterError) as result:
        adapter.inspect(
            make_environment(HostPlatform.WINDOWS)
        )

    assert result.value is error


def test_adapter_interrupt_not_suppressed():
    adapter = FailingAdapter(KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        adapter.inspect(
            make_environment(HostPlatform.WINDOWS)
        )
