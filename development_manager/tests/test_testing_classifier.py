import pytest

from development_manager.execution.testing_registry import TestRegistry as Registry
from development_manager.execution.testing_profiles import (
    TestProfileRegistry as Profiles,
    TestPlatform as Platform,
)
from development_manager.execution.testing_classifier import suggest_profiles


@pytest.mark.parametrize("filename, category", [
    ("test_example.py", "unit"),
    ("test_real_example.py", "integration"),
    ("test_api_security.py", "security"),
    ("test_runtime_recovery.py", "recovery"),
    ("test_system.py", "system"),
    ("test_benchmark.py", "performance"),
])
def test_category(filename, category):
    registry = Registry(
        "a" * 40,
        {"tests/" + filename: b"def test_value(): pass"},
    )

    assert suggest_profiles(registry)[0].category.value == category


def test_linux_worker_host():
    registry = Registry("a" * 40, {
        "tests/test_linux_worker_service.py": b"def test_value(): pass",
    })

    assert suggest_profiles(registry)[0].platform is Platform.WINDOWS


def test_unknown_platform():
    registry = Registry("a" * 40, {
        "tests/test_general.py": b"def test_value(): pass",
    })

    assert suggest_profiles(registry)[0].platform is None


def test_suggestions_do_not_authorize_execution():
    registry = Registry("a" * 40, {
        "tests/test_windows_client.py": b"def test_value(): pass",
    })

    suggestions = suggest_profiles(registry)
    profiles = Profiles(registry)

    assert len(suggestions) == 1
    assert len(profiles.unassigned) == 1
    assert profiles.for_platform(Platform.WINDOWS) == ()
