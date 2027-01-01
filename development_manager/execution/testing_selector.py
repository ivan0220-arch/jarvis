import hashlib
import json

from dataclasses import dataclass, asdict

from development_manager.execution.testing_registry import (
    TestRegistry,
    TestRegistryError,
)
from development_manager.execution.testing_profiles import (
    TestProfileRegistry,
    TestPlatform,
    TestCategory,
)
from development_manager.execution.testing_catalog import CollectedTestCatalog
from development_manager.execution.testing_impact import TestingImpactReport


@dataclass(frozen=True, slots=True)
class SelectedTestFile:
    path: str
    sha256: str
    platform: TestPlatform
    category: TestCategory
    timeout_seconds: int
    node_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TestSelectionPlan:
    registry_digest: str
    profiles_digest: str
    catalog_digest: str
    full_suite: bool
    files: tuple[SelectedTestFile, ...]
    blockers: tuple[str, ...]

    @property
    def ready(self):
        return bool(self.files) and not self.blockers

    @property
    def case_count(self):
        return sum(len(item.node_ids) for item in self.files)

    @property
    def digest(self):
        return hashlib.sha256(json.dumps(
            asdict(self), sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()


class TestSelector:
    def __init__(self, registry, profiles, catalog):
        if (
            type(registry) is not TestRegistry
            or type(profiles) is not TestProfileRegistry
            or type(catalog) is not CollectedTestCatalog
        ):
            raise TypeError("Invalid selection inputs")

        if not registry.digest == profiles.registry_digest == catalog.registry_digest:
            raise TestRegistryError("Selection snapshot mismatch")

        self._registry = registry
        self._profiles = profiles
        self._catalog = catalog

    def select(self, impact, *, available_platforms):
        if type(impact) is not TestingImpactReport:
            raise TypeError("Invalid impact report")

        if impact.registry_digest != self._registry.digest:
            raise TestRegistryError("Stale impact report")

        if (
            type(available_platforms) is not tuple
            or not available_platforms
            or any(
                type(item) is not TestPlatform or item is TestPlatform.BOTH
                for item in available_platforms
            )
            or len(set(available_platforms)) != len(available_platforms)
        ):
            raise TestRegistryError("Invalid available platforms")

        files = []
        blockers = []

        if not impact.catalog_complete:
            blockers.append("Incomplete test catalog")

        if impact.requires_full_suite:
            targets = tuple(record.path for record in self._registry.records)
        else:
            targets = impact.required_files

            if (
                type(targets) is not tuple
                or not targets
                or any(type(path) is not str for path in targets)
                or len(set(targets)) != len(targets)
                or targets != impact.related_files
                or any(self._registry.get(path) is None for path in targets)
            ):
                raise TestRegistryError("Invalid targeted selection")

        for path in targets:
            profile = self._profiles.get(path)
            cases = self._catalog.for_file(path)

            if profile is None:
                blockers.append("Unassigned: " + path)
                continue

            if not cases:
                blockers.append("No collected cases: " + path)
                continue

            platform = (
                available_platforms[0]
                if profile.platform is TestPlatform.BOTH
                else profile.platform
            )

            if platform not in available_platforms:
                blockers.append("Platform unavailable: " + path)
                continue

            files.append(SelectedTestFile(
                path, profile.sha256, platform,
                profile.category, profile.timeout_seconds,
                tuple(case.node_id for case in cases),
            ))

        return TestSelectionPlan(
            self._registry.digest,
            self._profiles.digest,
            self._catalog.digest,
            impact.requires_full_suite,
            tuple(files) if not blockers else (),
            tuple(blockers),
        )
