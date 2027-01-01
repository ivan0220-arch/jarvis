import hashlib
import json

from dataclasses import dataclass, asdict
from enum import StrEnum

from development_manager.execution.testing_registry import (
    TestRegistry,
    TestRegistryError,
)


class TestPlatform(StrEnum):
    WINDOWS = "windows"
    LINUX = "linux"
    BOTH = "both"


class TestCategory(StrEnum):
    UNIT = "unit"
    INTEGRATION = "integration"
    SYSTEM = "system"
    SECURITY = "security"
    RECOVERY = "recovery"
    PERFORMANCE = "performance"


@dataclass(frozen=True, slots=True)
class TestProfile:
    path: str
    sha256: str
    platform: TestPlatform
    category: TestCategory
    timeout_seconds: int = 60

    def __post_init__(self):
        if type(self.platform) is not TestPlatform:
            raise TestRegistryError("Invalid platform")

        if type(self.category) is not TestCategory:
            raise TestRegistryError("Invalid category")

        if type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 600:
            raise TestRegistryError("Invalid timeout")

        if type(self.path) is not str or type(self.sha256) is not str:
            raise TestRegistryError("Invalid profile identity")


class TestProfileRegistry:
    def __init__(self, registry, profiles=()):
        if type(registry) is not TestRegistry:
            raise TypeError("Invalid test registry")

        if type(profiles) is not tuple or len(profiles) > len(registry.records):
            raise TestRegistryError("Invalid profile collection")

        self._registry = registry
        self._profiles = {}

        for profile in profiles:
            if type(profile) is not TestProfile:
                raise TestRegistryError("Invalid test profile")

            record = registry.get(profile.path)

            if record is None or record.sha256 != profile.sha256:
                raise TestRegistryError("Stale test profile")

            if profile.path in self._profiles:
                raise TestRegistryError("Duplicate test profile")

            self._profiles[profile.path] = profile

        manifest = {
            "version": 1,
            "registry_digest": registry.digest,
            "profiles": [
                asdict(profile)
                for _, profile in sorted(self._profiles.items())
            ],
        }

        self._digest = hashlib.sha256(json.dumps(
            manifest, sort_keys=True, separators=(",", ":")
        ).encode()).hexdigest()

    @property
    def registry_digest(self):
        return self._registry.digest

    @property
    def digest(self):
        return self._digest

    @property
    def unassigned(self):
        return tuple(
            record.path for record in self._registry.records
            if record.path not in self._profiles
        )

    def get(self, path):
        return self._profiles.get(path)

    def for_platform(self, platform):
        if type(platform) is not TestPlatform or platform is TestPlatform.BOTH:
            raise TestRegistryError("Invalid execution platform")

        return tuple(
            profile for _, profile in sorted(self._profiles.items())
            if profile.platform in (platform, TestPlatform.BOTH)
        )
