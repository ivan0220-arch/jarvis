import pytest

from development_manager.execution.testing_registry import (
    TestRegistry as Registry,
    TestRegistryError as RegistryError,
)

REVISION = "a" * 40
PATH = "jarvis/tests/test_example.py"
OTHER = "jarvis/tests/test_other.py"


def test_static_discovery():
    source = b"""
raise RuntimeError("SOURCE MUST NEVER EXECUTE")

def test_first():
    pass

async def test_second():
    pass

class TestExample:
    def test_third(self):
        pass

def helper():
    pass
"""

    registry = Registry(REVISION, {PATH: source})

    assert registry.definition_count == 3
    assert registry.get(PATH).test_ids == (
        "jarvis.tests.test_example.TestExample.test_third",
        "jarvis.tests.test_example.test_first",
        "jarvis.tests.test_example.test_second",
    )


def test_deterministic_digest():
    first = {PATH: b"def test_a(): pass", OTHER: b"def test_b(): pass"}
    second = dict(reversed(list(first.items())))

    assert Registry(REVISION, first).digest == Registry(REVISION, second).digest


def test_modified_source():
    original = Registry(REVISION, {PATH: b"def test_a(): pass"})
    changed = Registry(REVISION, {PATH: b"def test_a(): assert True"})

    assert original.digest != changed.digest


def test_input_copy():
    files = {PATH: b"def test_a(): pass"}
    registry = Registry(REVISION, files)
    digest = registry.digest

    files.clear()

    assert registry.definition_count == 1
    assert registry.digest == digest


@pytest.mark.parametrize("path", [
    "../test_example.py",
    "C:/test_example.py",
    "jarvis/tests/../test_example.py",
    "jarvis/tests/helper.py",
    "jarvis//test_example.py",
    "unrelated/test_example.py",
])
def test_invalid_path(path):
    with pytest.raises(RegistryError):
        Registry(REVISION, {path: b"def test_a(): pass"})


def test_invalid_source():
    with pytest.raises(RegistryError):
        Registry(REVISION, {PATH: b"def test_a(:"})


def test_case_collision():
    with pytest.raises(RegistryError):
        Registry(REVISION, {
            PATH: b"def test_a(): pass",
            "jarvis/Tests/test_example.py": b"def test_b(): pass",
        })


def test_source_limit(monkeypatch):
    monkeypatch.setattr(Registry, "MAX_FILE_BYTES", 5)

    with pytest.raises(RegistryError):
        Registry(REVISION, {PATH: b"def test_a(): pass"})


def test_changed_revision():
    files = {PATH: b"def test_a(): pass"}

    assert Registry(REVISION, files).digest != Registry("b" * 40, files).digest


def test_empty_collection():
    with pytest.raises(RegistryError):
        Registry(REVISION, {})
