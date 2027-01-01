from dataclasses import replace

import pytest

from development_manager.execution.testing_registry import (
    TestRegistry as Registry,
    TestRegistryError as RegistryError,
)
from development_manager.execution.testing_profiles import (
    TestProfile as Profile,
    TestProfileRegistry as Profiles,
    TestPlatform as Platform,
    TestCategory as Category,
)


@pytest.fixture
def env():
    paths = tuple(f"tests/test_{name}.py" for name in "abcd")

    registry = Registry(
        "a" * 40,
        {path: b"def test_value(): pass" for path in paths},
    )

    profiles = tuple(
        Profile(
            path,
            registry.get(path).sha256,
            platform,
            Category.UNIT,
        )
        for path, platform in zip(paths, (
            Platform.WINDOWS, Platform.LINUX, Platform.BOTH,
        ))
    )

    return registry, profiles, paths


def test_platform_routing(env):
    registry, profiles, paths = env
    manager = Profiles(registry, profiles)

    assert manager.for_platform(Platform.WINDOWS) == (
        profiles[0], profiles[2],
    )

    assert manager.for_platform(Platform.LINUX) == (
        profiles[1], profiles[2],
    )

    assert manager.unassigned == (paths[3],)
    assert manager.get(paths[3]) is None


def test_profile_digest(env):
    registry, profiles, _ = env

    assert Profiles(registry, profiles).digest == Profiles(
        registry, tuple(reversed(profiles))
    ).digest

    assert Profiles(registry, profiles).digest != Profiles(
        registry, (replace(profiles[0], timeout_seconds=120),)
    ).digest


def test_stale_profile(env):
    registry, profiles, _ = env

    with pytest.raises(RegistryError):
        Profiles(registry, (replace(profiles[0], sha256="0" * 64),))


def test_unknown_file(env):
    registry, profiles, _ = env

    with pytest.raises(RegistryError):
        Profiles(registry, (replace(profiles[0], path="tests/test_missing.py"),))


def test_duplicate_profile(env):
    registry, profiles, _ = env

    with pytest.raises(RegistryError):
        Profiles(registry, (profiles[0], profiles[0]))


@pytest.mark.parametrize("timeout", [0, 601, True, 1.5])
def test_invalid_timeout(env, timeout):
    _, profiles, _ = env

    with pytest.raises(RegistryError):
        replace(profiles[0], timeout_seconds=timeout)


def test_invalid_platform(env):
    _, profiles, _ = env

    with pytest.raises(RegistryError):
        replace(profiles[0], platform="windows")


def test_invalid_category(env):
    _, profiles, _ = env

    with pytest.raises(RegistryError):
        replace(profiles[0], category="unit")


def test_invalid_execution_platform(env):
    registry, profiles, _ = env

    with pytest.raises(RegistryError):
        Profiles(registry, profiles).for_platform(Platform.BOTH)
