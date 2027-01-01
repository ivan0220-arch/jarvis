import json

import pytest

from development_manager.execution.testing_registry import (
    TestRegistry as Registry,
    TestRegistryError as RegistryError,
)
from development_manager.execution.testing_catalog import CollectedTestCatalog


@pytest.fixture
def env():
    path = "tests/test_example.py"

    registry = Registry("a" * 40, {
        path: b"def test_value(): pass",
    })

    record = registry.get(path)

    report = {
        "version": 1,
        "registry_digest": registry.digest,
        "snapshot_revision": registry.revision,
        "case_count": 2,
        "cases": [
            {
                "path": path,
                "sha256": record.sha256,
                "node_id": path + "::test_value[" + name + "]",
            }
            for name in ("first", "second")
        ],
    }

    return registry, report


def encode(report):
    return json.dumps(
        report, sort_keys=True, separators=(",", ":")
    ).encode()


def test_parameterized_cases(env):
    registry, report = env

    catalog = CollectedTestCatalog(registry, encode(report))

    assert len(catalog.cases) == 2
    assert len(catalog.for_file("tests/test_example.py")) == 2
    assert len(catalog.digest) == 64
    assert catalog.cases[0] != catalog.cases[1]


@pytest.mark.parametrize("change", [
    "digest", "revision", "count", "sha256",
    "path", "node_id", "duplicate", "extra",
])
def test_invalid_catalog(env, change):
    registry, report = env

    if change == "digest":
        report["registry_digest"] = "0" * 64
    elif change == "revision":
        report["snapshot_revision"] = "b" * 40
    elif change == "count":
        report["case_count"] = 10
    elif change == "sha256":
        report["cases"][0]["sha256"] = "0" * 64
    elif change == "path":
        report["cases"][0]["path"] = "tests/test_missing.py"
    elif change == "node_id":
        report["cases"][0]["node_id"] = "unrelated::test_value"
    elif change == "duplicate":
        report["cases"][1] = report["cases"][0]
    elif change == "extra":
        report["command"] = "unexpected"

    with pytest.raises(RegistryError):
        CollectedTestCatalog(registry, encode(report))


def test_duplicate_json_key(env):
    registry, report = env

    raw = encode(report).replace(
        b'"version":1', b'"version":1,"version":1'
    )

    with pytest.raises(RegistryError):
        CollectedTestCatalog(registry, raw)


def test_changed_source(env):
    _, report = env

    registry = Registry("a" * 40, {
        "tests/test_example.py": b"def test_value(): assert True",
    })

    with pytest.raises(RegistryError):
        CollectedTestCatalog(registry, encode(report))
