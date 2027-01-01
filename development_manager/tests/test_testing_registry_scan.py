import pytest

from development_manager.execution.testing_registry import (
    TestRegistry as Registry,
    TestRegistryError as RegistryError,
)
from development_manager.execution.testing_registry_scan import scan_local_tests


def write(root, path, content):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return file


def test_project_scan(tmp_path):
    for path in (
        "jarvis/tests/test_first.py",
        "development_manager/tests/test_second.py",
        "tests/test_third.py",
    ):
        write(tmp_path, path, b"def test_value(): pass")

    write(tmp_path, "jarvis/tests/helper.py", b"invalid")
    write(tmp_path, "other/test_ignored.py", b"invalid")

    registry = scan_local_tests(tmp_path)

    assert len(registry.records) == 3
    assert registry.definition_count == 3


def test_source_not_executed(tmp_path):
    write(
        tmp_path, "jarvis/tests/test_source.py",
        b"raise RuntimeError('DO NOT EXECUTE')\ndef test_a(): pass",
    )

    assert scan_local_tests(tmp_path).definition_count == 1


def test_snapshot_identity(tmp_path):
    file = write(
        tmp_path, "tests/test_value.py", b"def test_a(): pass"
    )

    first = scan_local_tests(tmp_path)

    assert scan_local_tests(tmp_path).digest == first.digest

    file.write_bytes(b"def test_a(): assert True")

    assert scan_local_tests(tmp_path).digest != first.digest


def test_empty_project(tmp_path):
    with pytest.raises(RegistryError):
        scan_local_tests(tmp_path)


def test_file_limit(tmp_path, monkeypatch):
    write(tmp_path, "tests/test_value.py", b"def test_a(): pass")
    monkeypatch.setattr(Registry, "MAX_FILE_BYTES", 5)

    with pytest.raises(RegistryError):
        scan_local_tests(tmp_path)


def test_cache_excluded(tmp_path):
    write(tmp_path, "tests/test_value.py", b"def test_a(): pass")
    write(tmp_path, "tests/__pycache__/test_invalid.py", b"invalid")

    assert len(scan_local_tests(tmp_path).records) == 1
