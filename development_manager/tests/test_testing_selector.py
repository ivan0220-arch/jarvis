import json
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
from development_manager.execution.testing_catalog import CollectedTestCatalog
from development_manager.execution.testing_impact import TestingImpactReport as Impact
from development_manager.execution.testing_selector import TestSelector as Selector

PATHS = ("tests/test_a.py", "tests/test_b.py", "tests/test_c.py")
PLATFORMS = (Platform.WINDOWS, Platform.LINUX, Platform.BOTH)


def make_env(profile_count=3, case_count=3):
    registry = Registry("a" * 40, {
        path: b"def test_value(): pass" for path in PATHS
    })

    profiles = Profiles(registry, tuple(
        Profile(path, registry.get(path).sha256, platform, Category.UNIT)
        for path, platform in zip(PATHS[:profile_count], PLATFORMS)
    ))

    cases = [{
        "path": path,
        "sha256": registry.get(path).sha256,
        "node_id": path + "::test_value",
    } for path in PATHS[:case_count]]

    catalog = CollectedTestCatalog(registry, json.dumps({
        "version": 1,
        "registry_digest": registry.digest,
        "snapshot_revision": registry.revision,
        "case_count": len(cases),
        "cases": cases,
    }).encode())

    impact = Impact(
        registry.digest, ("jarvis.example",), ("jarvis.example",),
        (PATHS[0],), (PATHS[0],), (), True,
    )

    return Selector(registry, profiles, catalog), impact


def full(impact):
    return replace(impact, full_suite_reasons=("Full regression",))


def test_targeted_selection():
    selector, impact = make_env()

    plan = selector.select(
        impact, available_platforms=(Platform.WINDOWS,)
    )

    assert plan.ready
    assert plan.case_count == 1
    assert plan.files[0].path == PATHS[0]


def test_full_selection():
    selector, impact = make_env()

    plan = selector.select(
        full(impact),
        available_platforms=(Platform.LINUX, Platform.WINDOWS),
    )

    assert plan.ready
    assert plan.case_count == 3
    assert plan.files[2].platform is Platform.LINUX


@pytest.mark.parametrize("profile_count, case_count", [
    (2, 3),
    (3, 2),
])
def test_incomplete_profiles_or_cases(profile_count, case_count):
    selector, impact = make_env(profile_count, case_count)

    plan = selector.select(
        full(impact), available_platforms=PLATFORMS[:2]
    )

    assert not plan.ready
    assert not plan.files
    assert plan.blockers


def test_unavailable_platform():
    selector, impact = make_env()

    plan = selector.select(
        full(impact), available_platforms=(Platform.WINDOWS,)
    )

    assert not plan.ready
    assert not plan.files


def test_stale_impact():
    selector, impact = make_env()

    with pytest.raises(RegistryError):
        selector.select(
            replace(impact, registry_digest="0" * 64),
            available_platforms=PLATFORMS[:2],
        )


def test_incomplete_catalog():
    selector, impact = make_env()

    plan = selector.select(
        replace(impact, catalog_complete=False),
        available_platforms=PLATFORMS[:2],
    )

    assert not plan.ready
    assert not plan.files
